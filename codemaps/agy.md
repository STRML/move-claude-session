> Generated: 2026-12-15 | Base commit: d2503a7 | Token-lean codemap

# Antigravity mover

## Paths

- Entry point and implementation: `move-agy-session`
- End-to-end fixture: `tests/test_agy_e2e.py`
- Shared fixture utilities: `tests/fixture.py`

## Move flow

```text
main ─▶ accounts + list_rows ─▶ move(id, target)
                              ├─▶ find source DB and artifact_paths
                              ├─▶ check source/destination conversations + cache
                              ├─▶ copy_artifacts and install at destination
                              ├─▶ apply semantic changes to both caches
                              ├─▶ recheck accounts + source artifacts
                              ├─▶ remove source artifacts
                              └─▶ resume(target, id, cache entry)
```

`JSON_FILES` names conversation metadata and last-conversation caches. `ARTIFACTS` names database, SQLite sidecars, annotations, implicit data, presence locks, and brain state. `workspace()` reads `WorkspaceURIs` from a metadata summary. `main()` also owns `--list`, dry-run, and interactive selection.

Cache writes re-read each file and change only this conversation's entries. Rollback applies the inverse changes to the current cache contents, preserving unrelated entries.

Tests invoke the executable through `AgyMoveE2E.run_cli`; the fixture creates default and named accounts under a temporary HOME.
