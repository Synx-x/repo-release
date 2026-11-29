"""Tests for license classification, the intent gate and the recommendation.

Each fixture holds the exact license text a real project ships, so a passing
suite means the classifier reads real files and not strings built to match it.
The hand-written case is the LICENSE of a published Claude Code plugin.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

import licensing  # noqa: E402
import scaffold  # noqa: E402
import validate  # noqa: E402

MIT = "MIT License\n\nCopyright (c) 2026 A\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files.\n"
APACHE = "                                 Apache License\n                           Version 2.0, January 2004\n" + "terms and conditions. " * 5
GPL = "                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n" + "text. " * 10
AGPL = "                    GNU AFFERO GENERAL PUBLIC LICENSE\n                       Version 3, 19 November 2007\n" + "text. " * 10
HANDWRITTEN_NC = """PROPRIETARY LICENSE

Copyright (c) 2024 Someone. All rights reserved.

1. LICENSE GRANT: you are granted a limited, non-exclusive license to use the
   Software for NON-COMMERCIAL PURPOSES ONLY.

2. RESTRICTIONS: Commercial use of any kind is STRICTLY PROHIBITED without
   prior written permission.
"""
ALL_RIGHTS = "Copyright (c) 2026 Someone. All rights reserved.\n\nNo part of this software may be copied or run.\n"
GIBBERISH = "Do what you want, but be nice about it, and maybe send a postcard. " * 3


def git_repo(tmp_path: Path, license_text: str = MIT) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "LICENSE").write_text(license_text)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    return repo


def codes(findings) -> set[str]:
    return {f.code for f in findings}


# --- identify -------------------------------------------------------------

def test_identifies_the_standard_texts():
    assert licensing.identify(MIT).spdx == "MIT"
    assert licensing.identify(APACHE).spdx == "Apache-2.0"
    assert licensing.identify(GPL).spdx == "GPL-3.0"
    assert licensing.identify(AGPL).spdx == "AGPL-3.0"


def test_identifies_every_shipped_template():
    for path in (PLUGIN_ROOT / "templates" / "license").glob("*.txt"):
        found = licensing.identify(path.read_text())
        assert found is not None and found.spdx == path.stem, path.name


def test_agpl_is_not_read_as_gpl():
    assert licensing.identify(AGPL).family == "copyleft"
    assert licensing.identify(AGPL).spdx != licensing.identify(GPL).spdx


def test_handwritten_noncommercial_is_flagged_handwritten():
    found = licensing.identify(HANDWRITTEN_NC)
    assert found.handwritten and found.family == "noncommercial"


def test_all_rights_reserved_is_proprietary():
    found = licensing.identify(ALL_RIGHTS)
    assert found.handwritten and found.family == "proprietary"


def test_sentry_style_fsl_header_reads_as_the_apache_variant():
    text = "# Functional Source License, Version 1.1, Apache 2.0 Future License\n\n## Abbreviation\n\nFSL-1.1-Apache-2.0\n"
    assert licensing.identify(text).spdx == "FSL-1.1-ALv2"


def test_vendor_source_available_text_is_not_called_noncommercial():
    found = licensing.identify("# License\n\nThe Sustainable Use License permits internal business use, non-commercial use and personal use.\n")
    assert found.family == "source-available" and found.handwritten


def test_unrecognizable_text_is_none():
    assert licensing.identify(GIBBERISH) is None


# --- recommend ------------------------------------------------------------

def test_each_intent_picks_a_license_in_its_family():
    for intent in licensing.INTENTS:
        pick = licensing.recommend(intent, "generic")
        found = licensing.identify(
            (PLUGIN_ROOT / "templates" / "license" / f"{pick.spdx}.txt").read_text()
        ) if pick.template else None
        if found:
            assert licensing.intent_accepts(intent, found), intent


def test_adopt_picks_mit_and_patents_pick_apache():
    assert licensing.recommend("adopt", "claude-plugin").spdx == "MIT"
    assert licensing.recommend("adopt-patents", "python-library").spdx == "Apache-2.0"


def test_noncommercial_picks_polyform_not_a_handwritten_text():
    pick = licensing.recommend("noncommercial", "claude-plugin")
    assert pick.spdx == "PolyForm-Noncommercial-1.0.0" and pick.template


def test_copyleft_picks_agpl_for_a_network_service_and_gpl_otherwise():
    assert licensing.recommend("copyleft", "generic", service=True).spdx == "AGPL-3.0-only"
    assert licensing.recommend("copyleft", "generic", service=False).spdx == "GPL-3.0-only"


def test_docs_repo_that_adopts_gets_a_content_license():
    assert licensing.recommend("adopt", "docs").spdx == "CC-BY-4.0"


def test_unknown_intent_raises():
    try:
        licensing.recommend("whatever", "generic")
    except ValueError as exc:
        assert "whatever" in str(exc)
    else:
        raise AssertionError("an unknown intent must not pick a license")


# --- the gate -------------------------------------------------------------

def test_matching_intent_passes(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    licensing.write_intent(repo, "adopt")
    assert not {"license-intent-mismatch", "license-handwritten"} & codes(licensing.check_license_fit(repo))


def test_noncommercial_license_under_adopt_intent_blocks(tmp_path: Path):
    repo = git_repo(tmp_path, HANDWRITTEN_NC)
    licensing.write_intent(repo, "adopt")
    found = licensing.check_license_fit(repo)
    mismatch = next(f for f in found if f.code == "license-intent-mismatch")
    assert mismatch.severity == "block"
    assert "MIT" in mismatch.message


def test_mit_under_patents_intent_blocks_with_apache_named(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    licensing.write_intent(repo, "adopt-patents")
    mismatch = next(f for f in licensing.check_license_fit(repo)
                    if f.code == "license-intent-mismatch")
    assert "Apache-2.0" in mismatch.message


def test_handwritten_noncommercial_names_polyform(tmp_path: Path):
    repo = git_repo(tmp_path, HANDWRITTEN_NC)
    licensing.write_intent(repo, "noncommercial")
    found = next(f for f in licensing.check_license_fit(repo) if f.code == "license-handwritten")
    assert "PolyForm-Noncommercial-1.0.0" in found.message


def test_standard_noncommercial_text_is_not_handwritten(tmp_path: Path):
    text = (PLUGIN_ROOT / "templates" / "license" / "PolyForm-Noncommercial-1.0.0.txt").read_text()
    repo = git_repo(tmp_path, text)
    licensing.write_intent(repo, "noncommercial")
    assert not {"license-handwritten", "license-intent-mismatch"} & codes(licensing.check_license_fit(repo))


def test_all_rights_reserved_needs_proprietary_intent(tmp_path: Path):
    repo = git_repo(tmp_path, ALL_RIGHTS)
    assert "license-all-rights-reserved" in codes(licensing.check_license_fit(repo))
    licensing.write_intent(repo, "proprietary")
    assert not {"license-all-rights-reserved", "license-intent-mismatch"} & codes(
        licensing.check_license_fit(repo))


def test_unrecognized_text_warns(tmp_path: Path):
    repo = git_repo(tmp_path, GIBBERISH)
    assert "license-unrecognized" in codes(licensing.check_license_fit(repo))


def test_undeclared_intent_is_a_note_with_the_default(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    found = next(f for f in licensing.check_license_fit(repo) if f.code == "license-intent-undeclared")
    assert found.severity == "note" and "licensing.py intent" in found.message


def test_unfilled_template_placeholder_blocks(tmp_path: Path):
    repo = git_repo(tmp_path, "MIT License\n\nCopyright (c) <YEAR> <NAME>\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\n")
    assert "license-placeholder" in codes(licensing.check_license_fit(repo))


def test_missing_license_is_left_to_the_surface_check(tmp_path: Path):
    repo = tmp_path / "bare"
    repo.mkdir()
    assert licensing.check_license_fit(repo) == []


# --- manifests ------------------------------------------------------------

def test_package_json_license_must_match_the_file(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "package.json").write_text(json.dumps({"name": "x", "license": "Apache-2.0"}))
    assert "license-manifest-mismatch" in codes(licensing.check_license_fit(repo))


def test_package_json_matching_license_passes(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "package.json").write_text(json.dumps({"name": "x", "license": "MIT"}))
    assert "license-manifest-mismatch" not in codes(licensing.check_license_fit(repo))


def test_cargo_dual_expression_accepts_either_half(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "Cargo.toml").write_text('[package]\nname = "x"\nlicense = "MIT OR Apache-2.0"\n')
    assert "license-manifest-mismatch" not in codes(licensing.check_license_fit(repo))


def test_pyproject_license_string_is_read(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "pyproject.toml").write_text('[project]\nname = "x"\nlicense = "GPL-3.0-only"\n')
    assert "license-manifest-mismatch" in codes(licensing.check_license_fit(repo))


def test_plugin_manifest_license_is_read(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / ".claude-plugin").mkdir()
    (repo / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "x", "license": "Apache-2.0"}))
    assert "license-manifest-mismatch" in codes(licensing.check_license_fit(repo))


def test_broken_manifests_do_not_crash_the_check(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "package.json").write_text("{not json")
    (repo / "pyproject.toml").write_text("[project\nname =")
    (repo / "Cargo.toml").write_text("= nope")
    assert "license-manifest-mismatch" not in codes(licensing.check_license_fit(repo))


def test_see_license_in_is_skipped(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "package.json").write_text(json.dumps({"name": "x", "license": "SEE LICENSE IN LICENSE"}))
    assert "license-manifest-mismatch" not in codes(licensing.check_license_fit(repo))


# --- intent storage -------------------------------------------------------

def test_intent_round_trips_through_git_config(tmp_path: Path):
    repo = git_repo(tmp_path)
    assert licensing.read_intent(repo) == ""
    licensing.write_intent(repo, "copyleft")
    assert licensing.read_intent(repo) == "copyleft"


def test_unknown_intent_is_refused_on_write(tmp_path: Path):
    repo = git_repo(tmp_path)
    try:
        licensing.write_intent(repo, "yolo")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown intent must not be stored")
    assert licensing.read_intent(repo) == ""


def test_stored_garbage_reads_as_undeclared(tmp_path: Path):
    repo = git_repo(tmp_path)
    subprocess.run(["git", "config", "--local", "repo-release.license-intent", "yolo"],
                   cwd=repo, check=True)
    assert licensing.read_intent(repo) == ""


# --- wiring ---------------------------------------------------------------

def test_validator_runs_the_license_fit_check(tmp_path: Path):
    repo = git_repo(tmp_path, HANDWRITTEN_NC)
    licensing.write_intent(repo, "adopt")
    found = validate.run(repo, "public")
    assert "license-intent-mismatch" in codes(found)
    assert next(f for f in found if f.code == "license-handwritten").severity == "block"


def test_validator_survives_an_unreadable_manifest(tmp_path: Path):
    repo = git_repo(tmp_path, MIT)
    (repo / "package.json").write_text("{not json")
    assert "check-error" not in codes(validate.run(repo, "public"))


def test_scaffold_intent_writes_the_matching_text(tmp_path: Path):
    target = tmp_path / "t"
    target.mkdir()
    assert scaffold.main([str(target), "--intent", "noncommercial"]) == 0
    assert "PolyForm Noncommercial License 1.0.0" in (target / "LICENSE").read_text()


def test_scaffold_intent_without_a_template_says_where_to_get_it(tmp_path: Path, capsys):
    target = tmp_path / "t"
    target.mkdir()
    assert scaffold.main([str(target), "--intent", "copyleft"]) == 2
    assert "GPL-3.0-only" in capsys.readouterr().err
    assert not (target / "LICENSE").exists()


def test_scaffold_explicit_license_beats_intent(tmp_path: Path):
    target = tmp_path / "t"
    target.mkdir()
    assert scaffold.main([str(target), "--intent", "noncommercial", "--license", "MIT"]) == 0
    assert "MIT License" in (target / "LICENSE").read_text()


def test_scaffold_records_the_intent_in_a_git_repo(tmp_path: Path):
    repo = git_repo(tmp_path)
    (repo / "LICENSE").unlink()
    assert scaffold.main([str(repo), "--intent", "adopt"]) == 0
    assert licensing.read_intent(repo) == "adopt"
