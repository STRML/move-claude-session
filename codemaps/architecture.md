> Generated: 2026-12-15 | Base commit: d2503a7 | Token-lean codemap

# move-claude-session

Python 3 command-line scripts move Claude Code or Antigravity sessions; launchers are `move-claude-session` and `move-agy-session`.

## Commands

| Purpose | Command |
|---|---|
| Tests | `python3 -m unittest discover -v tests` |
| Move Claude session | `./move-claude-session <id> <account>` |
| Move Antigravity conversation | `./move-agy-session <id> <account>` |

## Where to Edit

| Task / Symptom | Start Here | Subsystem Map |
|---|---|---|
| Antigravity artifact moves | `move-agy-session::move` | `agy.md` |
| Antigravity listing/resume | `move-agy-session::main` | `agy.md` |
| Antigravity regression tests | `tests/test_agy_e2e.py::AgyMoveE2E` | `agy.md` |
| Claude session moves | `move-claude-session::main` | — |
| Claude end-to-end tests | `tests/test_e2e.py` | — |

## Codemaps Index

| File | Lines / KB | Read when... |
|---|---:|---|
| `agy.md` | 25 / 1.2 KB | Changing Antigravity move, cache, listing, or resume behavior |

## System Flow

```text
move-agy-session ─▶ parse args ─▶ list / move
                                  ├─▶ profile roots + artifact scan
                                  ├─▶ stage, install, update caches, delete source
                                  └─▶ resume agy in recorded workspace
move-claude-session ─▶ parse args ─▶ Claude account/session transfer
tests/ ─▶ subprocess launchers + temporary HOME fixtures
```

## Invariants & Seams

- Antigravity account state lives below `~/.gemini/antigravity-cli` or `~/.agy-<name>/.gemini/antigravity-cli`.
- `tests/test_agy_e2e.py` drives the executable with an isolated HOME and PATH.
- The two launchers are standalone scripts; there is no package manifest or runtime dependency.
