> Generated: 2026-12-15 | Base commit: 838b229 | Token-lean codemap

# move-claude-session

Python 3 command-line scripts move Claude Code or Antigravity sessions; launchers are `move-claude-session` and `move-agy-session`.

## Commands

| Purpose | Command |
|---|---|
| Tests | `python3 -m unittest discover tests` |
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
| `agy.md` | 29 / 1.7 KB | Changing Antigravity move, cache, listing, or resume behavior |

## System Flow

```text
move-agy-session ─▶ parse args ─▶ list / move
                                  ├─▶ profile roots + artifact scan
                                  ├─▶ busy check ─▶ link artifacts ─▶ unlink source names
                                  ├─▶ destination caches ─▶ source caches
                                  └─▶ resume agy in recorded workspace
move-claude-session ─▶ parse args ─▶ Claude account/session transfer
tests/ ─▶ subprocess launchers + temporary HOME fixtures
```

## Invariants & Seams

- Antigravity account state lives below `~/.gemini/antigravity-cli` or `~/.agy-<name>/.gemini/antigravity-cli`.
- The mover links all file artifacts before unlinking source names; rollback checks inode identity.
- Cache changes run destination metadata, destination recents, source metadata, then source recents.
- `tests/test_agy_e2e.py` drives the executable with an isolated HOME and PATH.
- The two launchers are standalone scripts; there is no package manifest or runtime dependency.
