<h1 align="center">move-claude-session</h1>

<p align="center">
  Move a <a href="https://claude.com/claude-code">Claude Code</a> session to another account and pick up where you left off.
</p>

<p align="center">
  <a href="https://github.com/STRML/move-claude-session/actions/workflows/test.yml"><img alt="tests" src="https://github.com/STRML/move-claude-session/actions/workflows/test.yml/badge.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <img alt="no dependencies" src="https://img.shields.io/badge/dependencies-none-2ea44f">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<p align="center">
  <img alt="Picking a session, picking an account, resuming" src="demo/demo.gif" width="860">
</p>

If you run more than one Claude Code account (one per `CLAUDE_CONFIG_DIR`), each session lives in the account that started it. When that account hits its usage limit, the conversation is stuck there. `move-claude-session` moves the transcript and everything attached to it into another account, then resumes it.

```
by hand   quit ─▶ find the id ─▶ move the files ─▶ cd <project> ─▶ claude --resume <id>
with it   quit ─▶ move-claude-session ─▶ Enter ─▶ Enter
```

## Install

Python 3.9 or later. No dependencies.

```sh
git clone https://github.com/STRML/move-claude-session
ln -s "$PWD/move-claude-session/move-claude-session" ~/.local/bin/
```

Any directory on your `PATH` works in place of `~/.local/bin`.

## Use

Quit the session, then run this in the same terminal:

```sh
move-claude-session
```

1. Pick the session. The one you just quit is on top and already selected.
2. Pick the account to move it to. The one you moved to last time is preselected, and with only one other account this step is skipped.

If you list other machines (see [Other machines](#other-machines)), a machine step comes between the two.

It moves the session, `cd`s into the session's project directory, and resumes it under the new account.

<p align="center"><img alt="The session picker" src="demo/pick-session.png" width="860"><br><sub>1 · pick the session</sub></p>

<p align="center"><img alt="The account picker" src="demo/pick-account.png" width="860"><br><sub>2 · pick the account</sub></p>

<p align="center"><img alt="The move, then the resume" src="demo/done.png" width="860"><br><sub>3 · it moves and resumes</sub></p>

| Key | Action |
|---|---|
| <kbd>↑</kbd> <kbd>↓</kbd> | Move the selection |
| Type anything | Filter. Space-separated words must all match. |
| <kbd>Enter</kbd> | Pick |
| <kbd>Esc</kbd> | Cancel. Nothing changes. |

Rows marked `running` belong to a live Claude Code process and can't be picked until it exits.

### Sessions are grouped by where you are

```
── in this terminal     ran in this terminal pane                (up to 10)
── in this folder       its project is the current directory     (up to 20)
── all sessions         newest first, across every account       (up to 40)
```

Each session shows up once, in the first group it fits, newest first. "In this terminal" comes from [cmux](https://cmux.dev), which records the pane each Claude Code session runs in. Without cmux that group is left out, and the session you just quit tops "in this folder" instead.

The title on each row is the one Claude Code puts on the terminal tab: your `/rename` title, else the title Claude Code generated, else your first prompt.

### Without the picker

```sh
move-claude-session <session-id> <account>
```

This moves the session and prints the command to resume it. Add `-n` to see every file that would move. To move it to another machine, name the account there and the ssh host:

```sh
move-claude-session <session-id> school@server2
```

| Option | Effect |
|---|---|
| `-n`, `--dry-run` | Show what would move. Change nothing. |
| `--force` | Overwrite files already at the destination, and move a session that is still running. On another machine, also stash uncommitted changes in the checkout there instead of refusing. |
| `--no-code` | On another machine, move the session but not its git checkout. |
| `--resume` | With `<account>@<host>`, open the moved session on that machine the way the picker does, instead of printing the command. |
| `--list` | Print the picker's rows, with session IDs and groups, and exit. |

## move-agy-session

Move an Antigravity CLI conversation between local accounts with [move-agy-session](move-agy-session). From the repo root, install it with:

```sh
ln -s "$PWD/move-agy-session" ~/.local/bin/
```

Run `move-agy-session` for the picker, or `move-agy-session <id> <account>` to move directly. Add `-n` to preview. The move refuses while agy runs in either account; `--force` prints that it accepts this race. agy takes no lock, and no check run by this tool can close the window against an agy process that starts after the check. A writer can still update a cache between this tool's read and replace of that file, and a running agy's stale write-back can undo this tool's cache write. The tool defers SIGINT and SIGTERM until each cache replace and journal record, and each artifact link or unlink and its journal record, finish. SIGKILL during one of those steps is outside this guarantee and can leave a step without its journal record. The move carries the database and sidecars, annotations, implicit state, presence lock, brain directory, and matching entries in both conversation caches. Any destination artifact or cache entry for that id is refused, even with `--force`. From the picker it then resumes the conversation under the destination account; with `<id> <account>` it prints the resume command, and `--resume` opens it as the picker does.

## Accounts

An account is any config dir in your home directory with a `projects/` folder in it. Nothing to configure.

| Account | Config dir | `claude` runs with |
|---|---|---|
| `default` | `~/.claude` | `CLAUDE_CONFIG_DIR` unset |
| `<name>` | `~/.claude-<name>` | `CLAUDE_CONFIG_DIR=~/.claude-<name>` |

### Add an account

A moved session resumes with the new account's settings, skills, hooks and `CLAUDE.md`. If those differ from the old account's, the conversation continues with different tools and rules than it started with. To avoid that, symlink the shared config from `~/.claude` and keep only the login and the sessions separate:

```
~/.claude/                 default account, a real directory holding the shared config
~/.claude-work/
├── settings.json  ─▶ ~/.claude/settings.json
├── CLAUDE.md      ─▶ ~/.claude/CLAUDE.md
├── skills/ agents/ commands/ hooks/ plugins/ rules/  ─▶ ~/.claude/…
└── credentials, projects/, history                   stay per account
```

1. Make the config dir: `mkdir ~/.claude-work`.
2. Link the shared config into it:

   ```sh
   for f in settings.json CLAUDE.md skills agents commands hooks plugins rules; do
     [ -e ~/.claude/$f ] && ln -s ~/.claude/$f ~/.claude-work/$f
   done
   ```

   If `settings.json` points at a status line script inside `~/.claude`, link that script too.
3. Add a launcher at `~/.local/bin/claude-work` and make it executable:

   ```sh
   #!/bin/bash
   exec env CLAUDE_CONFIG_DIR="$HOME/.claude-work" claude "$@"
   ```

   Unlike a shell alias, a script runs from any shell, a cron job or a headless `claude-work -p`.
4. Run `claude-work` and log in with `/login`. Your first session there creates `projects/`, which is how this tool finds the account.

Keep `~/.claude` a real directory. An account switcher that replaces it with a symlink to `~/.claude-<name>` makes this tool list that account twice, once as `default`.

<details>
<summary><b>Have Claude Code set it up</b></summary>

<br>

Paste this into a Claude Code session:

```text
Set up a second Claude Code account on this machine that shares my config.
Ask me for the account name, then use it as NAME below.

1. Leave ~/.claude as it is. It must stay a real directory.
2. Create ~/.claude-NAME.
3. In ~/.claude-NAME, symlink each of these from ~/.claude that exists:
   settings.json, CLAUDE.md, skills, agents, commands, hooks, plugins,
   rules, and any status line script that settings.json references inside
   ~/.claude. Do not link credentials, projects/, history or session state.
4. Write an executable script at ~/.local/bin/claude-NAME:
       #!/bin/bash
       exec env CLAUDE_CONFIG_DIR="$HOME/.claude-NAME" claude "$@"
   Check that ~/.local/bin is on my PATH.
5. Tell me to run claude-NAME and log in with /login.
6. After I log in, check that /status in claude-NAME shows the new account,
   that plain claude still shows the old one, and that a skill in
   ~/.claude/skills is listed in both.
```

</details>

## Other machines

To move sessions to another machine, list its ssh alias in `~/.config/move-claude-session/hosts`, one per line (`$XDG_CONFIG_HOME` is respected):

```
server1
server2
```

`MOVE_CLAUDE_SESSION_HOSTS="server1 server2"` replaces the file. With no hosts listed there is no machine step, and the tool works exactly as before.

The picker then asks for the machine after the session. The machine you used last time is preselected:

```
Move to which machine?
❯   3/3

  local     this machine
  server1   over ssh
  server2   over ssh
```

The account step lists the `~/.claude` and `~/.claude-<name>` config dirs on that machine, read over ssh. An account you've logged in to but never run a session in has no `projects/` yet. It's still listed, and picking it creates `projects/`:

```
Move to which account on server2?  (now in school on this machine)
❯   3/3

  default   ~/.claude
  labs      ~/.claude-labs  no sessions yet
  school    ~/.claude-school
```

The other machine needs:

- an ssh login that works without a prompt (the tool runs ssh with `BatchMode=yes`, so a password or passphrase prompt fails instead of hanging);
- `sh`, `tar`, and `shasum` or `sha256sum`, which every Mac and most Linux machines have;
- `git` 2.29 or later, when the session's project is a git checkout (2.31 or later on this machine).

### The code goes too

When the session's project is a git checkout, the checkout moves with it, to the same absolute path on the other machine. No GitHub credentials are needed there, and nothing is committed or pushed here.

| On the other machine | What happens |
|---|---|
| No repo at that path | A new repo is made there, with `origin` set to this one's |
| The repo is there, on an older commit | The branch is fast-forwarded and checked out |
| The path is a worktree here, and its main repo is there | A worktree is added to that repo |
| The repo is there with the same commit and changes | Nothing. A rerun after a failed move gets here |
| The branch has commits this one lacks | Refused. Merge them first |
| The repo has uncommitted changes | Refused, or stashed with `--force` |
| The path holds something else, or another repo | Refused |
| A file this side adds is an ignored file there | Refused, so it isn't overwritten |

A repo with no commits yet is refused too: pass `--no-code` for it.

Then the working tree is laid over the checkout: modified, deleted and untracked files, but not ignored ones. Staged and unstaged changes arrive as plain working-tree changes, with nothing staged. A detached HEAD stays detached. A repo nested inside the working tree (a clone, or a worktree under `.claude/worktrees`) is skipped and named. A repo with submodules or Git LFS files is refused: check those out on the other machine yourself and pass `--no-code`.

`-n` lists the commits and files that would go:

```
would carry the code in /Users/you/git/api (main at c0eb765). It is checked out there, fast-forwarding main from d0890b0.
  1 commit to send
    c0eb765 Retry the invoice webhook with backoff
  3 changed files
    M  src/webhook.py
    D  src/old_retry.py
    A  tests/test_backoff.py
```

If the session's directory isn't there after that (a folder that isn't in a repo, or `--no-code`), the tool says so and prints the resume command instead of resuming in the wrong place.

After the move, it resumes the session on the other machine:

| Where you run it | What opens |
|---|---|
| In [cmux](https://cmux.dev) | a `cmux ssh` workspace running `cd <dir> && claude --resume <id>` |
| Anywhere else | the same command in this terminal, through `ssh -t` and a login shell |

The command sets `CLAUDE_CONFIG_DIR` to the account's config dir, the same thing the launcher in [Add an account](#add-an-account) does, or clears it for `default`.

`cmux session move` (cmux 0.65 and later) also moves a session to another machine, and carries the git checkout the same way. It has no option to pick the account, so it can't move a session from one account to another the way this tool does.

## How it works

<details>
<summary><b>What moves</b></summary>

<br>

Paths are relative to the account's config dir:

```
projects/<project>/<session-id>.jsonl     the transcript
projects/<project>/<session-id>/          subagent transcripts, saved tool output
projects/<project>/cship/<session-id>-*   cship caches
<any other dir>/*<session-id>*            file-history, tasks, session-env, ...
```

The session keeps its project folder name in the new account, so `claude --resume` finds it from the same working directory. Every old path inside the moved transcripts is rewritten to its new location, so saved tool output still resolves.

The move copies everything first, rewrites the copies, and deletes the originals only after that succeeds. If a copy fails, the copies are removed and the session is left untouched where it was.

</details>

<details>
<summary><b>How a move to another machine stays safe</b></summary>

<br>

```
here                                   server2
1  list accounts              ──ssh─▶  ~/.claude, ~/.claude-*
2  check the destination      ──ssh─▶  anything already there? project dir there?
3  send a tar of the session  ──ssh─▶  ~/.claude-school/.move-claude-session-<id>.partial/
4  send each file's SHA-256   ──ssh─▶  check each file, then move them into place
5  delete the originals here  ◀─────── only after step 4 reports done
```

Transcripts are rewritten before they're sent, so paths inside them point at the new account on the other machine. If a step fails, the staging folder is removed and nothing here changes. With `--force`, files it replaces on the other machine are set aside until the rest are in place, and put back if any move fails. Step 4 keeps running if the connection drops, so it either finishes or rolls back, but the tool can't tell which: it deletes nothing here and says so. Run the same move again. If the first one landed, it stops with "destination already exists".

An ssh alias that points back at this machine (`localhost`, say) is refused when the target is the session's own account, since the copy and the original would be the same files.

</details>

<details>
<summary><b>How the code gets there</b></summary>

<br>

The repo here is only read. Its working tree is saved as a commit, built with a temporary index in a scratch object store that borrows the repo's objects, so nothing is written to the repo, its index or its refs. A `git bundle` of that commit, minus the commits the other machine's refs already hold, goes over ssh with its SHA-256. The other machine checks the hash, fetches the bundle, checks out HEAD, restores the saved working tree over it, and checks the result against the saved commit.

The code goes before the session. If any step after the first change fails, the other machine is put back as it was, including the stash `--force` made and any folders it created, and nothing here changes. If the code lands and the session copy then fails, run the same move again: it finds the code already there and moves only the session.

</details>

<details>
<summary><b>How it knows a session is still running</b></summary>

<br>

The tool runs `claude agents --json` for every account at once. A session it lists with a live process is running. You can move a session the moment you quit it. If that command fails (say, `claude` isn't on your `PATH`), the tool stops rather than guess. Quit the session and pass `--force` to skip the check.

</details>

<details>
<summary><b>Title cache</b></summary>

<br>

Titles are cached in `~/.cache/move-claude-session/labels.json` (`$XDG_CACHE_HOME` is respected). Each entry is keyed on its transcript's size and mtime, so a session you just quit always shows its current title. On a machine with about 6,200 transcripts, a run takes about 0.3 s without the cache and under 0.1 s with it.

</details>

## What it relies on

Most of this is documented Claude Code behavior. Titles are the exception: Claude Code calls the transcript format internal and says it changes between versions, so a release can blank the titles. When that happens the tool falls back to your first prompt, and then to the session ID. Moves keep working.

| Need | Source | Documented |
|---|---|---|
| Where an account keeps sessions | `CLAUDE_CONFIG_DIR` | ✓ [env vars](https://code.claude.com/docs/en/env-vars) |
| Where a session's transcript is | `projects/<project>/<session-id>.jsonl`, long names truncated and hashed | ✓ [sessions](https://code.claude.com/docs/en/sessions#where-transcripts-are-stored) |
| Which sessions are running | `claude agents --json` | ✓ [agent view](https://code.claude.com/docs/en/agent-view) |
| Resuming | `claude --resume <session-id>` | ✓ [sessions](https://code.claude.com/docs/en/sessions#resume-a-session) |
| Session titles | `ai-title` and `custom-title` records in the transcript | ✗ internal format |
| Which terminal a session ran in | cmux's `~/.cmuxterm/claude-hook-sessions.json` | ✗ cmux internal, optional |
| Files besides the transcript | `file-history/`, `tasks/`, and other per-session entries | ✗ moved as found |

## Tests

```sh
python3 -m unittest discover -v tests
```

The tests build a fake home directory with three accounts and made-up sessions (`tests/fixture.py`), drive the picker through a real pseudo-terminal, and check what moved and how `claude` was launched. The screenshots come from the same fixture: `vhs demo/demo.tape` re-renders them.

The running check depends on `claude agents --json`, which CI can't reach. After a Claude Code update, check it against the real `claude` (it resumes one of your sessions and quits it, without sending a prompt):

```sh
cd <the session's project directory>
python3 tools/live-quit-check.py <session-id>
```

## License

[MIT](LICENSE)
