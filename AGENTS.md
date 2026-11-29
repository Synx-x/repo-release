# AGENTS.md

Canonical project guide. `CLAUDE.md` and `GEMINI.md` are five-line bridges that
import this file. Edit conventions here.

## What this is

A Claude Code plugin holding the publish surface, repository hygiene and release
discipline for any repo. Five skills explain the why. `scripts/validate.py`
decides whether the files hold, and `scripts/checklist.py` decides whether every
skill checklist step was done. `hooks/guard_publish.py` blocks the publish
command until both pass.

## Repo map

| Path | Holds |
|---|---|
| `skills/` | Five skills: publish, hygiene, versioning, agent-native, domain-gates |
| `scripts/validate.py` | The checker. Two profiles, exit 1 on a blocking finding |
| `scripts/domains.py` | Classifies a repo by domain, then gates on that domain's needs |
| `scripts/licensing.py` | Classifies the LICENSE, holds the owner's intent, picks a license, gates the fit |
| `scripts/checklist.py` | Every skill checklist line as a gate item: auto, remote or attest |
| `scripts/scaffold.py` | Copies the template set into a repo, never overwriting |
| `hooks/guard_publish.py` | Runs the validator on publish and release commands |
| `templates/repo/` | Every file a published repo needs, with a comment on why |
| `templates/license/` | MIT, Apache-2.0, PolyForm-Noncommercial-1.0.0 and FSL-1.1 texts, from SPDX |
| `tests/` | Fixture-repo tests for the validator and the scaffolder |

## Stack

| Layer | Choice |
|---|---|
| Language | Python 3.11+, standard library only |
| Test | pytest |
| CI | GitHub Actions, 3.11 to 3.13 |

## Build and run

```bash
python3 -m pytest tests -q
python3 scripts/validate.py . --profile release
python3 scripts/checklist.py . --profile release
python3 scripts/scaffold.py /tmp/probe --dry-run
```

## Golden rules

1. **A check blocks only on a defect the user can fix.** A finding nobody can
   act on gets the whole gate switched off. See
   `.agents/rules/check-design.md`.
2. **Every check has a test that fails without it.** A check with no failing
   test is a check nobody has seen work. See `.agents/rules/check-design.md`.
3. **The hook fails open.** A broken gate must never strand the publish it
   guards. See `.agents/rules/hook-contract.md`.
4. **No absolute path in a skill or template.** This plugin exists to stop
   exactly that reaching a published repo. See
   `.agents/rules/check-design.md`.
5. **The scaffolder never overwrites.** A scaffold that clobbers a
   hand-written README gets run once and never trusted again. See
   `.agents/rules/hook-contract.md`.
6. **Only the user grants an exception.** An escape the agent can type is an
   escape the agent takes, and the gate then holds nothing. See
   `.agents/rules/hook-contract.md`.
7. **Every skill checklist line has a gate item.** A line with no item is
   advice, and advice is skipped late in a session. See
   `.agents/rules/check-design.md`.
8. **A README describes the project, never the author's machine.** A README
   that reports its test rig reads as a personal note and loses the reader.
   See `.agents/rules/check-design.md`.
9. **Conventions hold regardless of visibility.** Every repo creation, private
   included, runs the `public` validator, and a warning blocks unless
   `KEEP_WARN` gives the reason it cannot. A warning is too easy to skip. See
   `.agents/rules/check-design.md`.

## Rules index

| Working on… | Read |
|---|---|
| Adding or narrowing a check | `.agents/rules/check-design.md` |
| A domain detector or gate | `.agents/rules/check-design.md` |
| The hook, its modes, its escapes | `.agents/rules/hook-contract.md` |
| A skill body | `.agents/rules/check-design.md` |

## Coding style

Standard library only, no dependencies. Type hints on module-level functions.
A docstring opens with what the module is for, then notes anything a reader
would otherwise re-derive.
