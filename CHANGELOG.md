# Changelog

All notable changes to this project are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.9.0] - 2026-12-04

### Changed

- **`[publish-ok]` works at any point in a session.** One approval now covers
  every publish and version edit in the session for two hours. Before, each
  approval covered one call, so a release that tags, pushes and creates a GitHub
  release needed three approvals.
- A message sent while the agent works now approves too. It skips
  `UserPromptSubmit`, so the publish check reads the session transcript for it.
  Only user-typed text counts, never tool output or assistant text.
- A typo of up to two letters still approves, so `[publlish-ok]` and
  `[publish ok]` work.

### Added

- The tamper guard refuses a write into a session transcript, because the
  transcript now carries the approval.

## [0.8.0] - 2026-11-29

### Added

- **License intent gate.** `scripts/licensing.py` reads the LICENSE, names its
  family, and compares it to the owner's declared intent: `adopt`,
  `adopt-patents`, `copyleft`, `noncommercial`, `source-available` or
  `proprietary`. A mismatch blocks and names the license that fits. Record the
  intent with `licensing.py intent . <intent>`.
- `check_license_fit` also blocks a manifest `license` field that disagrees
  with the file, an unfilled `<YEAR>` or `<NAME>`, a hand-written
  non-commercial text, and a bare all-rights-reserved notice without the
  `proprietary` intent.
- `scaffold.py --intent` picks the license text from the intent. Templates for
  PolyForm-Noncommercial-1.0.0, FSL-1.1-MIT and FSL-1.1-ALv2 join MIT and
  Apache-2.0.
- Two checklist items, `license-intent` and `license-fit`.

### Changed

- **Breaking:** every publish and every repo creation now needs a recorded
  license intent. To upgrade, ask the owner which intent they want, then run
  `scripts/licensing.py intent . <intent>` in each repo.
- `scaffold.py --license` no longer defaults to MIT when `--intent` is given.

## [0.7.0] - 2026-11-03

### Added

- `check_changelog_structure` blocks a changelog that drops the template's
  Keep a Changelog shape: the format statement, `## [Unreleased]`,
  `## [x.y.z] - YYYY-MM-DD` headings, a standard category under each version,
  or a compare link for each version. Check your changelog with
  `scripts/validate.py . --profile public`.
- `checklist.py --local` runs only the items that need neither GitHub nor a
  reader.

### Changed

- **Breaking:** a private `gh repo create` now runs the local checklist items
  too, so a missing scaffold file, bridge or rule file blocks it. To upgrade,
  run `scripts/scaffold.py` on the repo and fill every placeholder.

### Fixed

- The changelog's compare links stopped at 0.2.0. Every release now has one.

## [0.6.0] - 2026-11-03

### Added

- **README voice and structure gate.** `check_readme_voice` blocks a README
  line that names a test machine: a GPU, CPU or Apple chip model, `tested on`,
  `measured on`, or `my laptop`. It also blocks first person singular. A line
  stating a requirement passes, and code blocks are never scanned.
  `check_readme_structure` blocks a README without an architecture diagram or a
  tree map when the repo has two or more content directories, and warns
  otherwise.
- **About scan.** The hook checks each `--description` value with the same
  voice rule as the README.
- `readme-voice` checklist item, and the matching `publish-repo` checklist line.
- `--pre-tag` for CI, which checks a committed version before its tag exists.
  Only `tag-missing` stays a warning. The tree must still be clean.

### Changed

- **Breaking:** a warning blocks in every profile, domain warnings included,
  and ends in `(required)`. `KEEP_WARN` in `scripts/validate.py` lists the
  eight codes that stay warnings, each with its reason. `skill-long`,
  `bridge-long`, `cli-no-usage` and `cli-no-entrypoint` guess, so they block
  only at release. A pending version bump keeps `dirty-tree` and `tag-missing`
  as warnings. `package-json-invalid` now blocks outright. To upgrade, run
  `scripts/validate.py . --profile public --domain auto` and close every
  finding.
- **Breaking:** a private `gh repo create` now runs the `public` validator,
  because conventions hold regardless of visibility. It skips the checklist,
  which reads a live public page. To upgrade, keep private repos to the same
  conventions as public ones.
- The `description` item fails an About line that names a test machine or
  speaks in first person.
- A `mermaid` block counts as the README image for `readme-lead` and
  `readme-no-image`.

## [0.5.0] - 2026-10-25

### Changed

- **Breaking:** nothing is skipped silently. In 0.4.0 a repo without
  `AGENTS.md` skipped all nine agent-native items, so the missing file excused
  itself. Now a missing file fails its items. An item that genuinely does not
  apply blocks until a reader records why, with `attest na:<item>` or
  `attest na:<skill>`. To upgrade, scaffold the missing files with
  `scripts/scaffold.py` and record a review for each skill that does not apply.
- `docs-indexed` passes on a repo with no `docs/` instead of skipping, because
  the rule holds when there is nothing to index.

### Added

- `scaffold-complete` item: every file the scaffold writes must exist with its
  placeholders filled.
- `domain-review` item: the model reviews what the detected domain needs at
  runtime, adds it, and records a review naming that domain.
- A `.gitattributes` template, so the scaffold writes one.
- `.agents/workflows/release.md`, the release steps for this repo.

### Fixed

- `python-not-typed-marker` no longer fires on annotations in `tests/`. Tests
  are not shipped, so `py.typed` does nothing for them. Found by the first
  `domain-review` run, on `game-tune`.

## [0.4.0] - 2026-10-25

### Added

- `scripts/checklist.py`, the checklist gate. Every line of every skill's
  `## Checklist` is now a gate item the publish hook runs, with 41 items in all.
  Before this, the validator checked files and nothing checked the steps, so a
  skipped step met no resistance. Items are `auto` (code decides), `remote`
  (GitHub or the network decides) or `attest` (a reader decides, and records
  evidence against the HEAD commit). A new commit voids every attestation.
- `/repo-release:gate` runs the checklist and walks the open items.
- A drift test fails when a skill gains a checklist line the gate does not map.
- The hook now catches `git push --follow-tags`, a pushed version tag,
  `git -C DIR push`, `gh release edit --draft=false`, a `gh api` call that
  creates a release, and `uv`, `poetry` and `flit` publishes. It follows
  `cd DIR &&` to the directory the command acts on.
- A tamper guard. The hook refuses an edit to the installed plugin, a write to
  the approval store, and a settings change that sets `REPO_RELEASE_MODE` or
  disables the plugin. `off` mode does not lift it.
- Tests for `check_cli_tool`, `check_monorepo`, `check_docs` and
  `check_ignored_tracked`, which the new gate found untested.
- The `publish-repo` skill names a failure mode: a directory with no `.git` of
  its own resolves paths against the enclosing repo, so the guards misreport.
  Two evals pin it.

### Changed

- **Breaking:** only the user can grant an exception. `[publish-ok]` in a
  command and `[release-ok]` in a version edit no longer pass the gate, because
  the agent being gated could type them. To grant one exception, type
  `[publish-ok]` in your prompt instead. It covers the next publish or version
  edit in that session, within 30 minutes.

### Fixed

- `.env` is now ignored in this repo. The new `env-files` item caught it.

## [0.3.2] - 2026-10-24

### Added

- `check_claimed_counts`, warning. A README table row stating `| Hooks | 72 |`
  is a checkable claim, and nothing checked it before. harness-kit claimed 72
  hooks, 39 subagents, 11 skills and 891 tests against 105, 40, 19 and 2533 in
  the tree. Only a table row is read, because a number in prose is ambiguous and
  a gate that guesses at it cries wolf.
- The `publish-repo` skill now sets and reads back the GitHub About and topics.
  They live on GitHub, so no local check reaches them, and `harness-kit` was
  published with neither while reporting nothing.

## [0.3.1] - 2026-10-24

### Fixed

- A plugin with no `.env.example` no longer blocks. A plugin's variables are
  behaviour toggles rather than setup values, and a `.env` file cannot say what
  a toggle does. A plugin is now judged on whether its docs name the variables,
  and an undocumented one warns. A non-plugin still blocks, because a service
  really does need the file. Found by running the gate on `harness-kit`, which
  reads 150 variables and ships no sample.

## [0.3.0] - 2026-10-24

### Added

- `check_readme_images`, blocking. A README that embeds a local image missing
  from the repo renders a broken image on the published page. Remote images are
  not fetched, so the gate stays offline.
- `check_conformance`, warning only. Five conventions measured across 20
  top-starred repos on 2026-10-24: a security reporting route, a CI workflow, a
  dependency-update config, `.gitattributes`, and a `CONTRIBUTING.md`. Each
  finding states its measured ratio.
- The `publish-repo` skill now runs its own gate on a second, unrelated repo
  before trusting a new check. Every check here was written against this tree,
  and this tree passed all of them.

### Fixed

- The `mcp-server` transport check matched `sse` inside "accessible", so prose
  about accessibility satisfied it on a README that named no transport.

### Changed

- `.gitattributes`, `SECURITY.md` and `.github/dependabot.yml` added, because
  the new conformance checks fired on this repo.

## [0.2.2] - 2026-10-24

### Fixed

- The MCP transport check matched its tokens as substrings, so `sse` matched
  inside "accessible". A README about OCR passed the check while naming no
  transport. The tokens now match on word boundaries.

## [0.2.1] - 2026-10-24

### Added

- Four slash commands: `/repo-release:publish`, `/repo-release:hygiene`,
  `/repo-release:version` and `/repo-release:agent`. Each routes to one skill
  and runs the validator before touching the repo.
- A `plugin-path-missing` check, blocking. When `plugin.json` declares a
  `skills`, `commands` or `agents` path that does not exist, the harness loads
  nothing from it.

### Fixed

- `plugin.json` declared `"commands": ["./commands/"]` for a directory that did
  not exist. Every field check passed, because the field was present and
  well-formed. Only the path was wrong, and this gate did not look at paths.
- The README listed four slash commands under names the plugin never shipped,
  claimed four skills where five exist, and said the hook had never run against
  a real publish. All three were false.

## [0.2.0] - 2026-10-24

### Added

- Domain classification in `scripts/domains.py`. `--domain auto` detects the
  repo type from marker files in a fixed precedence order, then applies that
  type's gate. `--list-domains` prints the set.
- Eight domain gates: `claude-plugin`, `mcp-server`, `monorepo`, `rust-crate`,
  `node-library`, `python-library`, `docs`, `generic`.
- The `domain-gates` skill, recording which maintained repo each rule was
  measured on.

### Changed

- The hook runs `--domain auto` on every publish and release, so a plugin with
  an invalid manifest is refused before it can be installed by anyone.

## [0.1.1] - 2026-10-24

### Fixed

- A version bump now checks the version being written rather than the one on
  disk. Before, every bump passed, because the check read the release it was
  replacing.
- `plugin.json` counts as a version source, in both the validator and the hook.
  This plugin's own manifest was unguarded.

## [0.1.0] - 2026-10-24

### Added

- `validate.py`, checking a repo against the publish surface on `--profile
  public` and against version, changelog and tag coherence on `--profile
  release`. Exits 1 on a blocking finding.
- `scaffold.py`, copying the full template set into a repo without overwriting
  an existing file.
- Four skills: `publish-repo`, `repo-hygiene`, `repo-versioning` and
  `agent-native-repo`.
- `guard_publish.py`, refusing a publish or a release while a blocking finding
  stands. Fails open, and honours `[publish-ok]` and `[release-ok]` as logged
  one-shot escapes.
- Template set: README, AGENTS.md with CLAUDE.md and GEMINI.md bridges,
  CHANGELOG, CONTRIBUTING, SECURITY, `.env.example`, `.gitignore`, a CI
  workflow, and an example rule and workflow.
- MIT and Apache-2.0 license texts.

[Unreleased]: https://github.com/Synx-x/repo-release/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/Synx-x/repo-release/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Synx-x/repo-release/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Synx-x/repo-release/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/Synx-x/repo-release/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Synx-x/repo-release/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Synx-x/repo-release/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/Synx-x/repo-release/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Synx-x/repo-release/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Synx-x/repo-release/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/Synx-x/repo-release/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Synx-x/repo-release/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Synx-x/repo-release/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Synx-x/repo-release/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Synx-x/repo-release/releases/tag/v0.1.0
