# Pick the license from the owner's intent

Only the owner knows who may use the code. Ask, then record the answer. A
default of MIT is a decision made for the owner without asking.

## The intents

Run `licensing.py intents` for the live list. The table gives the pick for each.

| Intent | Pick | Use it when |
|---|---|---|
| `adopt` | MIT, or CC-BY-4.0 for a docs repo | the goal is reach, and commercial use is welcome |
| `adopt-patents` | Apache-2.0 | the same, and contributors must grant patent rights |
| `copyleft` | GPL-3.0-only, or AGPL-3.0-only for a service | changes that ship must stay open |
| `noncommercial` | PolyForm-Noncommercial-1.0.0 | free for personal use, and commercial use needs permission |
| `source-available` | FSL-1.1-MIT | competitors may not resell it, and it opens in two years |
| `proprietary` | an all-rights-reserved notice | the code is visible but nobody may reuse it |

## Steps

1. Run `licensing.py classify .` to read the license the repo has today.
2. Put the intents to the user and wait for the answer.
3. Run `scaffold.py . --intent <intent>` for a new repo. It writes the text and
   records the intent in the repo's git config.
4. For an existing repo, replace the LICENSE by hand, then run
   `licensing.py intent . <intent>`.

Copyleft and proprietary intents have no template here. `scaffold.py` prints
where to get the canonical text.

## What the gate blocks

- A LICENSE whose family does not match the recorded intent. The finding names
  the license that would fit.
- A manifest `license` field that disagrees with the file. The registry then
  advertises a grant the repo does not make.
- A hand-written license. GitHub reports one as `NOASSERTION`, so no reader can
  tell what it grants. A non-commercial intent has a standard text in PolyForm.
- A LICENSE that grants nothing, such as a bare all-rights-reserved notice,
  unless the intent is `proprietary`.

A text the tool cannot place only warns, because a valid license outside its
list is legitimate.

## Open gaps

The intent is a declaration, so an agent can record a convenient one. Only ask
the owner, and never infer the answer from the existing LICENSE. The gate does
not check dependency licenses against the pick.
