#!/usr/bin/env python3
"""Check that a repository is fit to be published, or fit to be released.

Two profiles:

    public    the repo conventions every repo keeps, private or public: the
              first screen, leaks, README voice and structure, conformance
    release   the public set, plus version, tag and changelog coherence

A warning blocks unless `escalate` names a reason it cannot, so a convention
is never one keystroke from skipped.

Exit codes: 0 clean or warnings only, 1 a blocking finding, 2 usage error.

    python3 validate.py /path/to/repo --profile public
    python3 validate.py . --profile release --json

The skills in this plugin explain why each check exists. This file only says
whether it holds. Keeping the judgment out of it means the same answer every
run, and the hook can depend on the exit code.

Read-only. Nothing here writes to the target repo.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

README_NAMES = ("README.md", "README.rst", "README.txt", "README")
LICENSE_NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING", "COPYING.md")
BRIDGE_NAMES = ("CLAUDE.md", "GEMINI.md", ".cursorrules")
AGENT_FACING = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".github/copilot-instructions.md",
    "CONTRIBUTING.md",
    "README.md",
)
MIN_README_BYTES = 400

# Machine-local path shapes. A shared repo must resolve these from the repo
# root, never from one author's home directory.
#
# `~/...` is deliberately absent. A tilde path is portable by construction, and
# a README documenting that config lives at `~/.webbridge/config.toml` is
# correct. The defect is a path naming one author's home, which only resolves
# on their machine.
LOCAL_PATH = re.compile(
    r"(?<![\w./-])(?:"
    r"/home/[A-Za-z0-9_.-]+/|"
    r"/Users/[A-Za-z0-9_.-]+/|"
    r"/srv/[A-Za-z0-9_.-]+/home/|"
    r"/mnt/[A-Za-z0-9_.-]+/|"
    r"[A-Za-z]:\\\\Users\\\\"
    r")"
)

# Highest-signal credential shapes. Deliberately narrow: a broad pattern turns
# every placeholder in a README into a blocker and the check gets switched off.
SECRETS = (
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{24,}\b")),
    ("openai-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
)

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__",
             ".pytest_cache", "dist", "build", ".mypy_cache", ".ruff_cache"}

SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf",
                 ".zip", ".gz", ".tar", ".whl", ".so", ".pyc", ".lock"}


@dataclass
class Finding:
    severity: str      # block | warn | note
    code: str
    message: str
    path: str = ""

    def line(self) -> str:
        where = f" [{self.path}]" if self.path else ""
        return f"{self.severity.upper():5s} {self.code}: {self.message}{where}"


def git(repo: Path, *args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout if out.returncode == 0 else ""


def is_git(repo: Path) -> bool:
    return git(repo, "rev-parse", "--git-dir").strip() != ""


def tracked(repo: Path) -> list[str]:
    return [p for p in git(repo, "ls-files").splitlines() if p]


def walk(repo: Path):
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            path = Path(root) / name
            if path.suffix.lower() in SKIP_SUFFIXES:
                continue
            yield path


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def first_existing(repo: Path, names) -> Path | None:
    for name in names:
        candidate = repo / name
        if candidate.exists():
            return candidate
    return None


# --- checks ---------------------------------------------------------------

def check_surface(repo: Path) -> list[Finding]:
    """The four things GitHub shows before anyone reads a line of code."""
    out = []
    readme = first_existing(repo, README_NAMES)
    if readme is None:
        out.append(Finding("block", "readme-missing",
                           "no README; the repo has no first screen"))
    else:
        size = len(readme.read_text(encoding="utf-8", errors="replace"))
        if size < MIN_README_BYTES:
            out.append(Finding("block", "readme-thin",
                               f"README is {size} bytes, under {MIN_README_BYTES}; "
                               "it does not yet say what this is and how to install it",
                               readme.name))
        else:
            out.append(Finding("note", "readme-ok", f"README present, {size} bytes",
                               readme.name))

    license_file = first_existing(repo, LICENSE_NAMES)
    if license_file is None:
        out.append(Finding("block", "license-missing",
                           "no LICENSE; nobody can legally reuse this"))
    else:
        text = read(license_file)
        if len(text.strip()) < 40:
            out.append(Finding("block", "license-thin",
                               "LICENSE exists but carries almost no text", license_file.name))
        else:
            out.append(Finding("note", "license-ok", "license present", license_file.name))
    return out


def check_ignored_tracked(repo: Path) -> list[Finding]:
    """Files git would ignore but is still tracking. Usually a build artefact
    committed before the ignore rule existed."""
    if not is_git(repo):
        return [Finding("note", "git-missing", "not a git repository; skipped git checks")]
    out = []
    ignored = git(repo, "ls-files", "-i", "-c", "--exclude-standard").splitlines()
    for path in [p for p in ignored if p]:
        out.append(Finding("block", "ignored-but-tracked",
                           "tracked although .gitignore excludes it", path))
    if not out:
        out.append(Finding("note", "ignored-clean", "no tracked file is excluded by .gitignore"))
    return out


def check_absolute_paths(repo: Path) -> list[Finding]:
    """An instruction pointing outside the repo resolves to nothing on another
    machine, and no one ever finds out."""
    out = []
    targets = [repo / name for name in AGENT_FACING if (repo / name).exists()]
    rules = repo / ".agents" / "rules"
    if rules.is_dir():
        targets.extend(sorted(rules.glob("*.md")))
    for path in targets:
        for number, line in enumerate(read(path).splitlines(), start=1):
            seen: set[str] = set()
            for match in LOCAL_PATH.finditer(line):
                token = match.group(0)
                if token in seen:
                    continue
                seen.add(token)
                out.append(Finding(
                    "block", "absolute-path",
                    f"line {number}: machine-local path {token!r}; "
                    "vendor the file into the repo or drop the reference",
                    path.relative_to(repo).as_posix(),
                ))
    if not out:
        out.append(Finding("note", "absolute-path-clean",
                           "no machine-local path in agent-facing files"))
    return out


def check_secrets(repo: Path) -> list[Finding]:
    out = []
    for path in walk(repo):
        text = read(path)
        if not text:
            continue
        for name, pattern in SECRETS:
            match = pattern.search(text)
            if match:
                rel = path.relative_to(repo).as_posix()
                out.append(Finding("block", "secret",
                                   f"{name} match; rotate it before publishing",
                                   rel))
                break
    if not out:
        out.append(Finding("note", "secret-clean", "no credential shape found in tracked text"))
    return out


def check_cited_paths(repo: Path) -> list[Finding]:
    """A rule that cites a moved file teaches an agent something false.

    Only tokens shaped like a repo path are checked. A dotted backtick span is
    usually a symbol, a method or a config key, and reporting those as missing
    files buries the real finding.
    """
    out = []
    sources = [repo / "AGENTS.md"]
    rules = repo / ".agents" / "rules"
    if rules.is_dir():
        sources.extend(sorted(rules.glob("*.md")))
    cited = re.compile(r"`([A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]+)`")
    missing = 0
    for path in [p for p in sources if p.exists()]:
        for token in cited.findall(read(path)):
            if token.startswith(("http", "/", "~")):
                continue
            if "/" not in token and "*" not in token:
                continue    # a bare dotted name is a symbol, not a file
            if "*" in token:
                if not list(repo.glob(token)):
                    missing += 1
                    out.append(Finding("warn", "cited-path-missing",
                                       f"glob {token!r} matches nothing",
                                       path.relative_to(repo).as_posix()))
                continue
            if not (repo / token).exists():
                missing += 1
                out.append(Finding("warn", "cited-path-missing",
                                   f"cites {token!r} which does not exist",
                                   path.relative_to(repo).as_posix()))
    if not missing:
        out.append(Finding("note", "cited-paths-ok", "every cited path resolves"))
    return out


SECURITY_LOCATIONS = ("SECURITY.md", ".github/SECURITY.md",
                      "docs/SECURITY.md", "docs/security.md")


def check_conformance(repo: Path) -> list[Finding]:
    """Conventions the best-maintained repos share, with the ratio measured.

    Counted across 20 repos on 2026-10-24: sindresorhus/got, sharkdp/bat,
    astral-sh/uv, pydantic/pydantic, vitejs/vite, microsoft/vscode,
    kubernetes/kubernetes, prometheus/prometheus, oven-sh/bun, denoland/deno,
    facebook/react, rust-lang/rust, golang/go, home-assistant/core,
    jesseduffield/lazygit, junegunn/fzf, neovim/neovim, tldraw/tldraw,
    shadcn-ui/ui, cli/cli.

    Nothing here blocks. A missing SECURITY.md is a gap in the repo, not a
    broken install, and a warning that fires on half the best repos in the
    world teaches people to ignore the gate.
    """
    out: list[Finding] = []

    if not any((repo / name).exists() for name in SECURITY_LOCATIONS):
        out.append(Finding("warn", "security-route-missing",
                           "no SECURITY.md in any standard location; a "
                           "researcher with a finding has nowhere to send it "
                           "(10 of 20 top repos ship one)"))
    elif not any((repo / name).is_file() for name in SECURITY_LOCATIONS):
        out.append(Finding("note", "security-route-ok",
                           "SECURITY.md present at a standard location"))

    workflows = repo / ".github" / "workflows"
    has_workflow = workflows.is_dir() and any(
        p.suffix in (".yml", ".yaml") for p in workflows.iterdir())
    if not has_workflow:
        out.append(Finding("warn", "ci-missing",
                           "no GitHub Actions workflow; a contributor's change "
                           "is checked by nobody (18 of 20 top repos ship one)"))

    has_bot = (repo / ".github" / "dependabot.yml").exists() or \
        (repo / ".github" / "dependabot.yaml").exists() or \
        (repo / "renovate.json").exists() or \
        (repo / ".github" / "renovate.json").exists() or \
        (repo / ".github" / "renovate.json5").exists()
    if not has_bot:
        out.append(Finding("note", "dep-updates-unconfigured",
                           "no dependabot or renovate config; dependency "
                           "updates arrive by luck (15 of 20 top repos ship one)"))

    attrs = repo / ".gitattributes"
    if not attrs.exists():
        out.append(Finding("warn", "gitattributes-missing",
                           "no .gitattributes; line endings depend on each "
                           "contributor's platform (15 of 20 top repos ship one)"))

    if not (repo / "CONTRIBUTING.md").exists() and \
            not (repo / ".github" / "CONTRIBUTING.md").exists():
        out.append(Finding("warn", "contributing-missing",
                           "no CONTRIBUTING.md; how to run the tests and what "
                           "a patch must carry stays unwritten (16 of 20 top "
                           "repos ship one)"))

    return out


def check_readme_images(repo: Path) -> list[Finding]:
    """A README image that 404s is the most visible publish failure.

    Two causes cover almost every case. The file is not in the repo, or the
    branch is wrong, which happens when a repo created on `master` documents
    `main` or the reverse. Both are checkable without a network call, so this
    check stays offline and deterministic.
    """
    out: list[Finding] = []
    readme = first_existing(repo, ("README.md", "README.rst", "README"))
    if readme is None:
        return [Finding("note", "readme-images-ok", "no README to check")]

    found = 0
    for image in re.findall(r"!\[[^\]]*\]\(([^)\s]+)", read(readme)):
        if image.startswith(("http://", "https://", "data:")):
            continue
        found += 1
        local = repo / image.lstrip("./")
        if not local.exists():
            out.append(Finding("block", "readme-image-missing",
                               f"README embeds {image!r}, which is not in the "
                               "repo; the published page shows a broken image",
                               readme.name))
    images = list(repo.glob("*.png")) + list(repo.glob("*.svg")) + \
        list(repo.glob("docs/**/*.png"))
    if not found and not images and "```mermaid" not in read(readme):
        out.append(Finding("note", "readme-no-image",
                           "no image in the README; anything with a visual "
                           "surface reads better with one"))
    if not out:
        out.append(Finding("note", "readme-images-ok",
                           f"{found} local image(s) resolve"))
    return out


# Covers os.environ["X"], os.environ.get("X"), os.getenv("X"), env("X") and
# process.env.X. A narrower pattern misses the getenv form, which is the common
# one in Python and produces a false all-clear.
ENV_IN_CODE = re.compile(
    r"""(?:os\.environ(?:\.get)?\s*[([]\s*["']([A-Z][A-Z0-9_]{2,})["']"""
    r"""|os\.getenv\s*\(\s*["']([A-Z][A-Z0-9_]{2,})["']"""
    r"""|env\s*\(\s*["']([A-Z][A-Z0-9_]{2,})["']"""
    r"""|process\.env\.([A-Z][A-Z0-9_]{2,}))"""
)


def check_env_example(repo: Path) -> list[Finding]:
    sample = repo / ".env.example"
    found: set[str] = set()
    for path in walk(repo):
        if path.name == ".env.example":
            continue
        # A fixture that contains os.getenv("X") is data, not a real read. Counting
        # it demands documentation for a variable nothing actually reads.
        if "tests" in path.relative_to(repo).parts or "fixtures" in path.relative_to(repo).parts:
            continue
        if path.suffix not in (".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"):
            continue
        for groups in ENV_IN_CODE.findall(read(path)):
            for name in groups:
                if name:
                    found.add(name)
    if not found:
        return [Finding("note", "env-none", "no environment variables read by the source")]
    if not sample.exists():
        # A plugin's variables are toggles, not setup values, and a .env cannot
        # say what a toggle does. Judge whether the docs name them instead.
        if (repo / ".claude-plugin").is_dir():
            documented = "".join(read(p) for p in repo.rglob("*.md")
                                 if ".git" not in p.parts)
            missing = sorted(n for n in found if n not in documented)
            if not missing:
                return [Finding("note", "env-ok",
                                f"all {len(found)} variable(s) named in the docs")]
            return [Finding("warn", "env-undocumented",
                            f"{len(missing)} of {len(found)} environment "
                            f"variables are named nowhere in the docs, "
                            f"starting with {', '.join(missing[:5])}")]
        return [Finding("block", "env-example-missing",
                        f"source reads {len(found)} environment variable(s) but there is "
                        "no .env.example listing them")]
    listed = sample.read_text(encoding="utf-8", errors="replace")
    missing = sorted(name for name in found if name not in listed)
    out = []
    for name in missing:
        out.append(Finding("warn", "env-undocumented",
                           f"{name} is read by the source but not in .env.example",
                           ".env.example"))
    if not missing:
        out.append(Finding("note", "env-ok", f"all {len(found)} variable(s) documented"))
    return out


CLAIM_ROW = re.compile(
    r"^\|\s*(Hooks|Subagents|Agents|Skills|Tests|Commands|Tools)\s*\|\s*(\d+)\s*\|",
    re.MULTILINE | re.IGNORECASE,
)

# How to count each claimed noun. A claim is only checked when the repo holds
# something countable under that shape, so a README in another layout is never
# falsely accused.
CLAIM_COUNTERS = {
    "hooks": lambda r: [p for p in (r / "hooks").glob("*.py")
                        if p.name not in ("run_hook.py", "stop_dispatch.py")],
    "agents": lambda r: [p for p in (r / "agents").glob("*.md")],
    "skills": lambda r: [p for p in (r / "skills").iterdir() if p.is_dir()],
    "commands": lambda r: [p for p in (r / "commands").glob("*.md")],
}


def check_claimed_counts(repo: Path) -> list[Finding]:
    """A README that states a count is making a checkable claim.

    harness-kit claimed 72 hooks while the repo held 107 hook files, 114 manifest
    rows and 49 wired entries. A stale number reads as carelessness, and it is
    the cheapest kind of false statement to catch, because the truth sits in the
    tree next to the sentence.

    Only a claim in a table row of the form `| Hooks | 72 |` is read. Prose
    numbers are ambiguous and a gate that guesses at them cries wolf.
    """
    out: list[Finding] = []
    readme = first_existing(repo, ("README.md", "README.rst"))
    if readme is None:
        return [Finding("note", "claims-ok", "no README to check")]
    text = read(readme)
    checked = 0
    for label, stated in CLAIM_ROW.findall(text):
        key = label.lower()
        if key == "subagents":
            key = "agents"
        counter = CLAIM_COUNTERS.get(key)
        if counter is None:
            continue
        try:
            actual = len(counter(repo))
        except OSError:
            continue
        if actual == 0:
            continue    # nothing under that shape, so the noun means something else
        checked += 1
        if int(stated) != actual:
            out.append(Finding("warn", "claimed-count-stale",
                               f"README claims {stated} {label.lower()} and the "
                               f"repo holds {actual}", readme.name))
    if not out:
        out.append(Finding("note", "claims-ok",
                           f"{checked} stated count(s) match the tree"
                           if checked else "no count claim to check"))
    return out


def check_agents_md(repo: Path) -> list[Finding]:
    out = []
    agents = repo / "AGENTS.md"
    if not agents.exists():
        out.append(Finding("warn", "agents-md-missing",
                           "no AGENTS.md; every AI tool has to rediscover the conventions"))
        return out
    out.append(Finding("note", "agents-md-ok", "AGENTS.md present"))
    for name in BRIDGE_NAMES:
        bridge = repo / name
        if not bridge.exists():
            continue
        text = read(bridge)
        if "AGENTS.md" not in text:
            out.append(Finding("warn", "bridge-diverges",
                               "exists but does not import AGENTS.md; it will drift",
                               name))
        elif len([ln for ln in text.splitlines() if ln.strip()]) > 12:
            out.append(Finding("warn", "bridge-long",
                               "bridge is over 12 lines; it should import AGENTS.md, not restate it",
                               name))
    return out


def check_hygiene(repo: Path) -> list[Finding]:
    out = []
    if not (repo / ".gitignore").exists():
        out.append(Finding("block", "gitignore-missing",
                           "no .gitignore; build output and local config will be committed"))
    for path in tracked(repo):
        if path.startswith(".venv/") or "/.venv/" in path or path.startswith("node_modules/"):
            out.append(Finding("block", "vendored-deps",
                               "dependency tree is tracked; nothing else in the repo is judged fairly",
                               path))
            break
    if not is_git(repo):
        return out
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    dirty = git(repo, "status", "--porcelain").strip()
    if dirty:
        out.append(Finding("warn", "dirty-tree",
                           "uncommitted changes; what you publish is not what you tested"))
    out.append(Finding("note", "branch", f"on branch {branch or 'detached'}"))
    if not out:
        out.append(Finding("note", "hygiene-ok", "ignore rules and tree state are clean"))
    return out


def check_release(repo: Path, expected: str = "") -> list[Finding]:
    """Version, tag and changelog must point at the same release.

    `expected` is the version a pending edit is about to write. The file on disk
    still holds the old one, so without it a version bump is always judged
    against the release it is replacing and always passes.
    """
    out = []
    version, source = None, ""
    pyproject = repo / "pyproject.toml"
    package = repo / "package.json"
    plugin = repo / ".claude-plugin" / "plugin.json"
    if pyproject.exists():
        match = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']',
                          read(pyproject), re.MULTILINE)
        if match:
            version, source = match.group(1), "pyproject.toml"
    if version is None and package.exists():
        try:
            version, source = json.loads(read(package)).get("version"), "package.json"
        except json.JSONDecodeError:
            pass
    if version is None and plugin.exists():
        try:
            version = json.loads(read(plugin)).get("version")
            source = ".claude-plugin/plugin.json"
        except json.JSONDecodeError:
            pass
    if version is None:
        out.append(Finding("block", "version-missing",
                           "no version in pyproject.toml, package.json or plugin.json"))
        return out
    if expected and expected != version:
        out.append(Finding("note", "version-pending",
                           f"checking the pending version {expected}, not {version} on disk"))
        version, source = expected, "pending edit"
    out.append(Finding("note", "version", f"{version} from {source}"))

    if re.fullmatch(r"0\.0\.0", version or ""):
        out.append(Finding("block", "version-placeholder",
                           "version is 0.0.0; set the version you mean to ship"))

    changelog = first_existing(repo, ("CHANGELOG.md", "CHANGES.md", "HISTORY.md"))
    if changelog is None:
        out.append(Finding("block", "changelog-missing",
                           "no CHANGELOG.md; a release with no recorded change is a bare tag"))
    elif version not in read(changelog):
        out.append(Finding("block", "changelog-stale",
                           f"CHANGELOG does not mention version {version}", changelog.name))
    else:
        out.append(Finding("note", "changelog-ok", f"CHANGELOG covers {version}",
                           changelog.name))

    if is_git(repo):
        tags = git(repo, "tag", "--list", f"v{version}").strip()
        if not tags:
            out.append(Finding("warn", "tag-missing",
                               f"no tag v{version}; release it with "
                               f"`git tag -a v{version} -m ...`"))
        else:
            out.append(Finding("note", "tag-ok", f"tag v{version} exists"))
    return out


# A README describes the project for every reader, so it never reports the
# author's own machine. These shapes name a test rig, not a requirement.
ENVIRONMENT_SHAPES = (
    ("a GPU model", re.compile(r"\b(?:RTX|GTX|Quadro)\s?-?\d{3,4}\b|\bRadeon\s+(?:RX\s+)?\d{3,4}\b")),
    ("a CPU model", re.compile(r"\b(?:i[3579]-\d{4,5}[A-Z]*|Ryzen\s+\d\s+\d{4}[A-Z]*)\b")),
    ("an Apple chip", re.compile(r"\bM[1-9]\s+(?:Pro|Max|Ultra)\b")),
    ("a test report", re.compile(r"\b(?:tested|measured|benchmarked|verified)\s+on\b", re.I)),
    ("the author's machine", re.compile(
        r"\b(?:my|our|this)\s+(?:own\s+)?(?:machine|laptop|desktop|pc|rig|box|setup|workstation)\b",
        re.I)),
    ("a laptop part", re.compile(r"\blaptop\s+(?:gpu|cpu|panel)\b", re.I)),
)

HARDWARE_LABELS = {"a GPU model", "a CPU model", "an Apple chip"}

# A line stating what a user needs is a requirement, which is the README's job.
REQUIREMENT_LINE = re.compile(r"\b(?:requires?|required|minimum|recommended|supported|needs?)\b", re.I)

# First person singular. `I/O` and `I-beam` are not the pronoun.
FIRST_PERSON = re.compile(r"(?<![\w/-])(?:I(?:'m|'ve|'d|'ll)?|[Mm]y|[Mm]e|[Mm]ine|[Mm]yself)(?![\w/-])")

FENCE = re.compile(r"^(\s*)(```|~~~)")
INLINE_CODE = re.compile(r"`[^`\n]*`")
TREE_GLYPH = re.compile(r"[├└]──")
DIAGRAM_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]*(?:arch|diagram|flow|overview|pipeline)[^)]*)\)", re.I)


def prose_lines(text: str) -> list[tuple[int, str]]:
    """README lines outside fenced code, with inline code removed."""
    out: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            out.append((number, INLINE_CODE.sub("", line)))
    return out


def voice_findings(text: str) -> list[str]:
    """Problems with one piece of public prose: environment reports and first person.

    Shared by the README check, the checklist's About read-back and the hook's
    `--description` scan, so all three judge the same way.
    """
    problems: list[str] = []
    for number, line in prose_lines(text):
        where = f"line {number}: " if "\n" in text else ""
        requirement = bool(REQUIREMENT_LINE.search(line))
        for label, shape in ENVIRONMENT_SHAPES:
            # A requirement may name hardware. It never excuses a test report.
            if requirement and label in HARDWARE_LABELS:
                continue
            match = shape.search(line)
            if match:
                problems.append(f"{where}names {label} ({match.group(0)!r})")
                break
        match = FIRST_PERSON.search(line)
        if match:
            problems.append(f"{where}first person ({match.group(0)!r})")
    return problems


def check_readme_voice(repo: Path) -> list[Finding]:
    """The README speaks about the project in a neutral voice, never about one machine."""
    readme = first_existing(repo, README_NAMES)
    if readme is None:
        return []
    out: list[Finding] = []
    for problem in voice_findings(read(readme)):
        if "first person" in problem:
            out.append(Finding("block", "readme-first-person",
                               f"{problem}; describe the project, not its author", readme.name))
        else:
            out.append(Finding("block", "readme-environment",
                               f"{problem}; a README states requirements, not the "
                               "machine it was tested on", readme.name))
    if not out:
        out.append(Finding("note", "readme-voice-ok", "README voice is neutral", readme.name))
    return out


def source_dirs(repo: Path) -> list[str]:
    """Top-level directories that hold project content, not tooling or caches."""
    return sorted(p.name for p in repo.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP_DIRS)


def check_readme_structure(repo: Path) -> list[Finding]:
    """An architecture diagram and a tree map, so a reader sees the shape before the code."""
    readme = first_existing(repo, README_NAMES)
    if readme is None:
        return []
    text = read(readme)
    # A repo with two or more content directories has a shape worth drawing.
    severity = "block" if len(source_dirs(repo)) >= 2 else "warn"
    out: list[Finding] = []
    if "```mermaid" not in text and not DIAGRAM_IMAGE.search(text):
        out.append(Finding(severity, "readme-diagram-missing",
                           "no architecture diagram; add a ```mermaid block or an image "
                           "named for the architecture", readme.name))
    if not TREE_GLYPH.search(text):
        out.append(Finding(severity, "readme-tree-missing",
                           "no tree map; add a fenced tree of the repo layout with a "
                           "one-line note per entry", readme.name))
    if not out:
        out.append(Finding("note", "readme-structure-ok",
                           "README carries a diagram and a tree map", readme.name))
    return out


CHANGELOG_CATEGORIES = {"Added", "Changed", "Deprecated", "Removed", "Fixed", "Security"}
VERSION_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+(?:[-+][\w.]+)?)\] - \d{4}-\d{2}-\d{2}$")
LINK_REFERENCE = re.compile(r"^\[([^\]]+)\]:\s+\S+", re.MULTILINE)


def check_changelog_structure(repo: Path) -> list[Finding]:
    """The changelog keeps the template's Keep a Changelog shape.

    The release check only asks whether the current version has an entry. A
    changelog can pass that and still drop the format statement, the
    categories or the compare links, which is how two repos drifted.
    """
    path = repo / "CHANGELOG.md"
    if not path.exists():
        return [Finding("block", "changelog-missing",
                        "no CHANGELOG.md; a reader cannot tell what changed between versions")]
    text = read(path)
    out: list[Finding] = []
    if "keepachangelog.com" not in text:
        out.append(Finding("block", "changelog-format-unstated",
                           "the header does not state the Keep a Changelog format", path.name))
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    if "## [Unreleased]" not in headings:
        out.append(Finding("block", "changelog-unreleased-missing",
                           "no `## [Unreleased]` section for the next change", path.name))
    references = set(LINK_REFERENCE.findall(text))
    sections = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    for section in sections:
        heading = "## " + section.splitlines()[0]
        if heading == "## [Unreleased]":
            if "Unreleased" not in references:
                out.append(Finding("block", "changelog-link-missing",
                                   "no `[Unreleased]:` compare link", path.name))
            continue
        match = VERSION_HEADING.match(heading)
        if not match:
            out.append(Finding("block", "changelog-heading-shape",
                               f"{heading!r} is not `## [x.y.z] - YYYY-MM-DD`", path.name))
            continue
        version = match.group(1)
        categories = re.findall(r"^### (.+)$", section, flags=re.MULTILINE)
        if not categories:
            out.append(Finding("block", "changelog-category-missing",
                               f"{version} has no `### Added`, `### Changed` or other category",
                               path.name))
        for category in categories:
            if category.strip() not in CHANGELOG_CATEGORIES:
                out.append(Finding("block", "changelog-category-unknown",
                                   f"{version} uses `### {category}`; use one of "
                                   f"{', '.join(sorted(CHANGELOG_CATEGORIES))}", path.name))
        if version not in references:
            out.append(Finding("block", "changelog-link-missing",
                               f"no `[{version}]:` link at the bottom", path.name))
    if not out:
        out.append(Finding("note", "changelog-structure-ok",
                           "changelog keeps the Keep a Changelog shape", path.name))
    return out


def check_license_fit(repo: Path) -> list[Finding]:
    """The LICENSE against the manifest and the owner's declared intent.

    The logic lives in licensing.py, which imports this module, so it loads
    here on first use.
    """
    import licensing
    return licensing.check_license_fit(repo)


PROFILES = {
    "public": (
        check_surface, check_license_fit, check_ignored_tracked, check_absolute_paths,
        check_secrets, check_cited_paths, check_env_example,
        check_agents_md, check_hygiene, check_readme_images, check_conformance,
        check_claimed_counts, check_readme_voice, check_readme_structure,
        check_changelog_structure,
    ),
    "release": (
        check_surface, check_license_fit, check_ignored_tracked, check_absolute_paths,
        check_secrets, check_cited_paths, check_env_example,
        check_agents_md, check_hygiene, check_readme_images, check_conformance,
        check_claimed_counts, check_readme_voice, check_readme_structure,
        check_changelog_structure, check_release,
    ),
}


# Conventions hold on every repo, private or public. A warning is easy to skip,
# so a warning blocks unless its code is listed here with the reason it cannot.
KEEP_WARN = {
    "check-error": "the tool crashed, and no repo change fixes it",
    "domain-unknown": "the detector could not classify the repo",
    "python-not-typed-marker": "right for a library, wrong for an app or CLI",
    "npm-no-exports": "right for a library, wrong for a CLI package",
    "mcp-registry-missing": "registry listing is optional, and wrong when private",
    "mcp-server-json-field": "registry listing is optional, and wrong when private",
    "license-unrecognized": "a standard license outside the fingerprint list is correct, "
                            "and the tool cannot tell it from a made-up one",
    "readme-diagram-missing": "emitted as a warning only for a single-folder repo",
    "readme-tree-missing": "emitted as a warning only for a single-folder repo",
}
# Sound rules that guess. Required at release, a warning before it.
RELEASE_REQUIRED = {"skill-long", "bridge-long", "cli-no-usage", "cli-no-entrypoint"}
# The hook checks a version edit before its commit and tag exist.
PENDING_BUMP_EXEMPT = {"dirty-tree", "tag-missing"}


def escalate(findings: list[Finding], profile: str, pending: bool,
             pre_tag: bool = False) -> list[Finding]:
    """Turn every warning that names a fixable convention into a blocking finding.

    `pending` is a version edit not yet committed. `pre_tag` is a committed
    version whose tag comes after CI passes, so only the tag may be missing.
    """
    keep = set(KEEP_WARN)
    if profile != "release":
        keep |= RELEASE_REQUIRED
    if pending:
        keep |= PENDING_BUMP_EXEMPT
    if pre_tag:
        keep.add("tag-missing")
    out = []
    for finding in findings:
        if finding.severity == "warn" and finding.code not in keep:
            finding = Finding("block", finding.code,
                              f"{finding.message} (required)", finding.path)
        out.append(finding)
    return out


def run(repo: Path, profile: str, expected: str = "", pre_tag: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    for check in PROFILES[profile]:
        try:
            if check is check_release:
                findings.extend(check(repo, expected))
            else:
                findings.extend(check(repo))
        except Exception as exc:  # a broken check must not hide the others
            findings.append(Finding("warn", "check-error",
                                    f"{check.__name__} failed: {exc}"))
    return escalate(findings, profile, pending=bool(expected), pre_tag=pre_tag)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate",
        description="Check a repository against the publish surface and release discipline.",
    )
    parser.add_argument("repo", nargs="?", default=".")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="public")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--quiet", action="store_true", help="blocking findings only")
    parser.add_argument(
        "--pre-tag",
        action="store_true",
        help="the version is committed and CI runs before its tag, so a missing tag only warns",
    )
    parser.add_argument(
        "--version",
        default="",
        help="check this version instead of the one on disk, for a pending bump",
    )
    parser.add_argument(
        "--domain",
        default="",
        help="domain gate to apply: auto to detect, a name to force, empty to skip",
    )
    parser.add_argument("--list-domains", action="store_true",
                        help="print the domains this can detect, then exit")
    args = parser.parse_args(argv)

    if args.list_domains:
        import domains as domain_mod
        for name, marker in domain_mod.list_domains():
            print(f"{name:16} {marker}")
        return 0

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"not a directory: {repo}", file=sys.stderr)
        return 2

    findings = run(repo, args.profile, args.version, args.pre_tag)
    resolved = ""
    if args.domain:
        import domains as domain_mod
        resolved, extra = domain_mod.check_domain(repo, args.domain)
        findings.extend(escalate(extra, args.profile, pending=bool(args.version),
                                 pre_tag=args.pre_tag))
    blocking = [f for f in findings if f.severity == "block"]
    warnings = [f for f in findings if f.severity == "warn"]

    if args.json:
        print(json.dumps({
            "repo": str(repo),
            "profile": args.profile,
            "domain": resolved,
            "ok": not blocking,
            "counts": {"block": len(blocking), "warn": len(warnings)},
            "findings": [asdict(f) for f in findings],
        }, indent=2))
    else:
        shown = blocking + warnings if args.quiet else findings
        for finding in shown:
            print(finding.line())
        print()
        verdict = "READY" if not blocking else "NOT READY"
        domain_note = f", domain {resolved}" if resolved else ""
        print(f"{verdict}: {len(blocking)} blocking, {len(warnings)} warning(s) "
              f"for profile {args.profile}{domain_note}")

    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
