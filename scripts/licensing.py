#!/usr/bin/env python3
"""Classify a repository's license, pick one from the owner's intent, and gate the fit.

A license is a decision about who may use the code, and only the owner knows
what they want. So the gate does two jobs. It reads what the LICENSE file
says, and it compares that to an intent the user declared. A mismatch blocks,
and the finding names the license that would fit.

Detection is deterministic: fingerprint phrases decide, no model. A text that
matches no standard fingerprint is classed by what it says it does, and a
hand-written one is flagged, because a lawyer-drafted standard text says the
same thing with a known meaning.

The intent is stored in the repo's own git config, so the publish hook reads it
without a flag. The skill asks the user, then records the answer.

    python3 licensing.py intents
    python3 licensing.py classify .
    python3 licensing.py recommend noncommercial --domain claude-plugin
    python3 licensing.py intent . noncommercial
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate import LICENSE_NAMES, Finding, first_existing, read  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = PLUGIN_ROOT / "templates" / "license"
INTENT_KEY = "repo-release.license-intent"
SPDX_PAGE = "https://spdx.org/licenses/{}.html"


# --- the vocabulary -------------------------------------------------------

@dataclass(frozen=True)
class Intent:
    summary: str
    families: tuple[str, ...]      # license families that satisfy it
    only: tuple[str, ...] = ()     # when set, only these SPDX ids satisfy it


INTENTS: dict[str, Intent] = {
    "adopt": Intent("anyone may use, change and ship it, commercial use included",
                    ("permissive",)),
    "adopt-patents": Intent("the same, plus an explicit patent grant from contributors",
                            ("permissive",), only=("Apache-2.0",)),
    "copyleft": Intent("anyone may use it, and changes that ship must stay open",
                       ("copyleft",)),
    "noncommercial": Intent("free for personal and research use, commercial use needs "
                            "your permission", ("noncommercial",)),
    "source-available": Intent("source is readable and usable, a competing product is "
                               "not allowed, and it becomes open source after two years",
                               ("source-available",)),
    "proprietary": Intent("the code is visible or shipped but nobody may reuse it",
                          ("proprietary",)),
}


@dataclass(frozen=True)
class Detected:
    spdx: str
    family: str          # permissive, copyleft, noncommercial, source-available, proprietary
    handwritten: bool = False


# Order matters: a specific text must win over the general one it quotes. The
# FSL text quotes the MIT and Apache texts, and the AGPL text quotes the GPL.
FINGERPRINTS: list[tuple[str, str, str]] = [
    # (spdx, family, phrase that appears in the standard text, lowercased)
    ("PolyForm-Noncommercial-1.0.0", "noncommercial", "polyform noncommercial license 1.0.0"),
    ("LicenseRef-Sustainable-Use", "source-available", "sustainable use license"),
    ("BUSL-1.1", "source-available", "business source license 1.1"),
    ("Elastic-2.0", "source-available", "elastic license 2.0"),
    ("SSPL-1.0", "source-available", "server side public license"),
    ("AGPL-3.0", "copyleft", "gnu affero general public license"),
    ("LGPL-3.0", "copyleft", "gnu lesser general public license"),
    ("GPL", "copyleft", "gnu general public license"),
    ("MPL-2.0", "copyleft", "mozilla public license version 2.0"),
    ("Apache-2.0", "permissive", "apache license version 2.0"),
    ("MIT", "permissive", "permission is hereby granted, free of charge, to any person obtaining a copy"),
    ("Unlicense", "permissive", "this is free and unencumbered software released into the public domain"),
    ("CC0-1.0", "permissive", "cc0 1.0 universal"),
    ("CC-BY-4.0", "permissive", "creative commons attribution 4.0 international"),
    ("BSL-1.0", "permissive", "boost software license"),
    ("Zlib", "permissive", "this software is provided 'as-is', without any express or implied warranty. in no event will the authors be held liable"),
    ("WTFPL", "permissive", "do what the fuck you want to"),
]

NONCOMMERCIAL_WORDS = re.compile(r"non-?commercial", re.IGNORECASE)
PROPRIETARY_WORDS = re.compile(r"all rights reserved|proprietary", re.IGNORECASE)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def identify(text: str) -> Detected | None:
    """Name the license a text is, or classify a hand-written one by what it does."""
    flat = _squash(text)
    if "functional source license" in flat:
        apache = "fsl-1.1-alv2" in flat or "fsl-1.1-apache-2.0" in flat
        return Detected("FSL-1.1-ALv2" if apache else "FSL-1.1-MIT", "source-available")
    for spdx, family, phrase in FINGERPRINTS:
        if phrase in flat:
            if spdx == "LicenseRef-Sustainable-Use":
                return Detected(spdx, family, handwritten=True)
            if spdx == "GPL":
                spdx = "GPL-2.0" if "version 2, june 1991" in flat else "GPL-3.0"
            return Detected(spdx, family)
    if "redistribution and use in source and binary forms" in flat:
        return Detected("BSD-3-Clause" if "neither the name" in flat else "BSD-2-Clause",
                        "permissive")
    if "permission to use, copy, modify, and/or distribute this software" in flat:
        return Detected("ISC" if "provided that the above copyright notice" in flat else "0BSD",
                        "permissive")
    if NONCOMMERCIAL_WORDS.search(text):
        return Detected("LicenseRef-Custom-Noncommercial", "noncommercial", handwritten=True)
    if PROPRIETARY_WORDS.search(text):
        return Detected("LicenseRef-Proprietary", "proprietary", handwritten=True)
    return None


def intent_accepts(intent: str, found: Detected) -> bool:
    spec = INTENTS[intent]
    if spec.only:
        return found.spdx in spec.only
    return found.family in spec.families


# --- the pick -------------------------------------------------------------

@dataclass(frozen=True)
class Pick:
    spdx: str
    template: bool      # scaffold.py can write this one
    reason: str
    source: str         # where to get the canonical text when there is no template


def recommend(intent: str, domain: str, service: bool = False) -> Pick:
    """Pick the license that satisfies an intent.

    `service` is true for a repo that runs as a network service. A copyleft
    GPL leaves a hosted service free to keep its changes private, and the AGPL
    closes that gap.
    """
    if intent not in INTENTS:
        raise ValueError(f"unknown intent {intent!r}; use one of {', '.join(INTENTS)}")
    if intent == "adopt":
        if domain == "docs":
            spdx, why = "CC-BY-4.0", "a docs repo holds prose, and CC-BY-4.0 is the content license for it"
        else:
            spdx, why = "MIT", "the shortest permissive text, and the common choice for plugins, CLIs and libraries"
    elif intent == "adopt-patents":
        spdx, why = "Apache-2.0", "permissive, with an explicit patent grant that MIT lacks"
    elif intent == "copyleft":
        if service:
            spdx, why = "AGPL-3.0-only", "this repo runs as a service, and the AGPL covers users who reach it over a network"
        else:
            spdx, why = "GPL-3.0-only", "changes that ship must stay open"
    elif intent == "noncommercial":
        spdx, why = ("PolyForm-Noncommercial-1.0.0",
                     "a lawyer-drafted text with an SPDX id, in place of a hand-written one")
    elif intent == "source-available":
        spdx, why = ("FSL-1.1-MIT",
                     "blocks a competing product, then becomes MIT on the second anniversary; "
                     "FSL-1.1-ALv2 does the same into Apache-2.0")
    else:
        spdx, why = ("LicenseRef-Proprietary",
                     "write an all-rights-reserved notice, and have terms for any grant reviewed")
    template = (TEMPLATES / f"{spdx}.txt").exists()
    source = "" if template or spdx.startswith("LicenseRef") else SPDX_PAGE.format(spdx)
    return Pick(spdx, template, why, source)


# --- reading the repo -----------------------------------------------------

SERVICE_FILES = ("Dockerfile", "docker-compose.yml", "docker-compose.yaml",
                 "compose.yml", "compose.yaml")


def is_service(repo: Path) -> bool:
    return any((repo / name).exists() for name in SERVICE_FILES)


def _git(repo: Path, *args: str) -> tuple[int, str]:
    try:
        out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                             text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return out.returncode, out.stdout.strip()


def read_intent(repo: Path) -> str:
    """The intent the user recorded, or empty. A stored value outside the vocabulary reads as empty."""
    code, value = _git(repo, "config", "--local", "--get", INTENT_KEY)
    return value if code == 0 and value in INTENTS else ""


def write_intent(repo: Path, intent: str) -> None:
    if intent not in INTENTS:
        raise ValueError(f"unknown intent {intent!r}; use one of {', '.join(INTENTS)}")
    code, _ = _git(repo, "config", "--local", INTENT_KEY, intent)
    if code != 0:
        raise RuntimeError(f"could not record the intent: {repo} is not a git repo")


def manifest_license(repo: Path) -> tuple[str, str] | None:
    """(file, SPDX expression) from the first manifest that declares one."""
    def load_json(rel: str):
        path = repo / rel
        try:
            return json.loads(read(path)) if path.is_file() else None
        except ValueError:
            return None      # an invalid manifest is reported by its own check

    def load_toml(rel: str):
        path = repo / rel
        try:
            return tomllib.loads(read(path)) if path.is_file() else None
        except tomllib.TOMLDecodeError:
            return None

    data = load_json("package.json")
    if isinstance(data, dict) and data.get("license"):
        value = data["license"]
        return "package.json", value.get("type", "") if isinstance(value, dict) else str(value)
    data = load_json(".claude-plugin/plugin.json")
    if isinstance(data, dict) and isinstance(data.get("license"), str):
        return ".claude-plugin/plugin.json", data["license"]
    data = load_toml("Cargo.toml")
    if data and isinstance(data.get("package", {}).get("license"), str):
        return "Cargo.toml", data["package"]["license"]
    data = load_toml("pyproject.toml")
    if data:
        value = data.get("project", {}).get("license") \
            or data.get("tool", {}).get("poetry", {}).get("license")
        if isinstance(value, dict):
            value = value.get("text")
        if isinstance(value, str) and value:
            return "pyproject.toml", value
    return None


def _norm(spdx: str) -> str:
    spdx = spdx.strip().upper()
    spdx = re.sub(r"-ONLY$|-OR-LATER$|\+$", "", spdx)
    return spdx


def _manifest_matches(expression: str, found: Detected) -> bool:
    if expression.upper().startswith("SEE LICENSE"):
        return True
    tokens = [t for t in re.split(r"\s+(?:OR|AND|WITH)\s+|[()]", expression, flags=re.IGNORECASE) if t.strip()]
    if found.handwritten:
        return any(t.strip().upper() in ("UNLICENSED", "PROPRIETARY")
                   or t.strip().upper().startswith("LICENSEREF-") for t in tokens)
    return _norm(found.spdx) in {_norm(t) for t in tokens}


# --- the gate -------------------------------------------------------------

PLACEHOLDER = re.compile(r"<(?:YEAR|NAME)>")


def check_license_fit(repo: Path) -> list[Finding]:
    """Compare the LICENSE to the manifest and to the owner's declared intent.

    Source: the data-goblin/claude-code-mcp-reload LICENSE, a hand-written
    non-commercial text GitHub reports as NOASSERTION. It reads as a license,
    and no tool can say what it grants.
    """
    license_file = first_existing(repo, LICENSE_NAMES)
    if license_file is None:
        return []      # check_surface already blocks a missing file
    text = read(license_file)
    name = license_file.name
    out: list[Finding] = []

    if PLACEHOLDER.search(text):
        out.append(Finding("block", "license-placeholder",
                           "LICENSE still holds a <YEAR> or <NAME> placeholder", name))

    found = identify(text)
    intent = read_intent(repo)

    import domains as domain_mod
    domain = domain_mod.detect(repo)
    pick = recommend(intent or "adopt", domain, is_service(repo))

    if found is None:
        out.append(Finding("warn", "license-unrecognized",
                           "LICENSE matches no standard text this check knows, so it cannot "
                           "say what the license grants; use the SPDX text for the license "
                           "you mean", name))
        return out

    if found.handwritten and found.family == "proprietary" and intent != "proprietary":
        out.append(Finding("warn", "license-all-rights-reserved",
                           "LICENSE grants nothing, so nobody may copy or run this; declare "
                           "intent proprietary, or pick an open license", name))
    elif found.handwritten and found.family == "noncommercial":
        want = recommend("noncommercial", domain)
        out.append(Finding("warn", "license-handwritten",
                           f"LICENSE is a hand-written non-commercial text. {want.spdx} "
                           "covers the same intent in a standard text with an SPDX id", name))

    manifest = manifest_license(repo)
    if manifest and not _manifest_matches(manifest[1], found):
        out.append(Finding("block", "license-manifest-mismatch",
                           f"{manifest[0]} says {manifest[1]} but LICENSE reads as "
                           f"{found.spdx}; the registry shows one and the repo grants the other",
                           manifest[0]))

    if not intent:
        out.append(Finding("note", "license-intent-undeclared",
                           f"LICENSE reads as {found.spdx} ({found.family}); no intent is "
                           "declared, so nothing says it is the one wanted. Ask the owner, "
                           "then run `licensing.py intent . <intent>`", name))
    elif not intent_accepts(intent, found):
        out.append(Finding("block", "license-intent-mismatch",
                           f"intent is {intent} ({INTENTS[intent].summary}), but LICENSE reads "
                           f"as {found.spdx} ({found.family}). Use {pick.spdx}: {pick.reason}",
                           name))
    return out


# --- command line ---------------------------------------------------------

def _describe(repo: Path) -> dict:
    import domains as domain_mod
    text_file = first_existing(repo, LICENSE_NAMES)
    found = identify(read(text_file)) if text_file else None
    intent = read_intent(repo)
    domain = domain_mod.detect(repo)
    pick = recommend(intent or "adopt", domain, is_service(repo))
    return {
        "domain": domain,
        "service": is_service(repo),
        "license_file": text_file.name if text_file else "",
        "detected": asdict(found) if found else None,
        "manifest": manifest_license(repo),
        "intent": intent,
        "fits": bool(found and intent and intent_accepts(intent, found)),
        "recommended": asdict(pick),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="licensing", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("intents", help="list the intents and what each means")
    c = sub.add_parser("classify", help="report the license, the intent and the pick")
    c.add_argument("repo", nargs="?", default=".")
    r = sub.add_parser("recommend", help="pick a license for an intent")
    r.add_argument("intent", choices=sorted(INTENTS))
    r.add_argument("--domain", default="generic")
    r.add_argument("--service", action="store_true")
    i = sub.add_parser("intent", help="record the owner's intent in the repo's git config")
    i.add_argument("repo")
    i.add_argument("value", choices=sorted(INTENTS))
    args = parser.parse_args(argv)

    if args.cmd == "intents":
        for name, spec in INTENTS.items():
            pick = recommend(name, "generic")
            print(f"{name:17} {pick.spdx:30} {spec.summary}")
        print("\ncopyleft picks AGPL-3.0-only for a repo that runs as a service, "
              "and a docs repo that adopts gets CC-BY-4.0.")
        return 0
    if args.cmd == "recommend":
        print(json.dumps(asdict(recommend(args.intent, args.domain, args.service)), indent=2))
        return 0
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"not a directory: {repo}", file=sys.stderr)
        return 2
    if args.cmd == "intent":
        try:
            write_intent(repo, args.value)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"recorded intent {args.value} for {repo}")
        return 0
    print(json.dumps(_describe(repo), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
