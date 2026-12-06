# Rules for the team's coding agents

These rules apply to every coding agent that works in this repo for Elias, Johannes or Peter (Claude Code, Codex or any other). They make sure that no two agents build the same thing and that everyone can see who works on what.

## Start of every session

- Run `python3 scripts/workboard.py`. It lists open PRs with person, branch, folders and last activity, pushed branches without a PR, folders touched by two PRs, and the next sync. Claude Code gets the workboard at session start and the changes at most every 20 minutes through the hooks in `.claude/settings.json`. Codex and other agents run it themselves at session start, before creating files and at least every 30 minutes.
- If the workboard shows that someone already works on your task or folder, do not build a second version. Tell your person and wait for their decision.

## One task: one worktree, one branch, one draft PR

- Every writing session works in its own worktree on a branch of the same name: `git worktree add .claude/worktrees/<name> -b <name> origin/main`. Never write in the main checkout or in another session's worktree. `.claude/worktrees/` must be git-ignored: if `git check-ignore -q .claude/worktrees/x` fails, add the line `.claude/worktrees/` to `.git/info/exclude`.
- Open a draft PR against `main` right after the first commit (a sub-task targets its parent branch). Title: `[WIP] <task> (<responsible person>)`. The description states goal, folders and files, status and next step. Keep it current.
- Before you create a file or folder, check the workboard. A folder in someone else's open PR belongs to that PR until it is merged. Ask its person before you change it.
- Commit in small steps. Push your own branch after every commit, at least every 30 minutes. Pushing your own branch needs no further approval.
- No session merges into `main`. When the work is done, set the PR to "Ready for review"; Elias or Johannes merges. Never force-push a branch that someone else works on, and never rewrite `main`.

## Sync

- Syncs, Pacific time: Saturday 18:00 and 21:00; Sunday 00:00, 02:00, 07:00 and 10:00; submission Sunday 13:00.
- Before every sync, and whenever the workboard reports that `main` moved: `git fetch origin && git merge origin/main`, resolve conflicts, run the checks, push.
- At every sync, update the PR description and report to your person in this form:

  ```
  STATUS <branch> PR #<n> <HH:MM> PT
  Done: <results, with file paths>
  Next: <next result and when it will be ready>
  Blocked: <what you need from whom, or "nothing">
  ```

- A sync briefing sent to a session uses the form below. The session merges `origin/main`, follows changed tasks and replies with STATUS within 10 minutes.

  ```
  SYNC <HH:MM> PT. Next sync <HH:MM> PT.
  Decisions: <decisions that affect this session, or "none">
  main: <commit>. Merge it now.
  Your task: <task> (<person>), PR #<n>. <unchanged | changed: ...>
  Taken by others: <folder or task: person, PR>. Do not touch.
  Due by next sync: <concrete result>
  ```

## Data, numbers and writing

- `scripts/calllog.py` logs every PangeAI toolkit call in `data/calllog.jsonl`. Claude Code does this through the hook in `.claude/settings.json`; without the hook, run `python3 -I scripts/calllog.py sync <session transcript .jsonl>` before you commit. The log merges by union (`.gitattributes`). Do not edit or reorder its lines.
- Every number in the twin, the README or the film needs a `call_id` from the call log. Read numbers from `data/numbers.json`. Write the numbers of your area to `data/numbers.d/<area>.json`; `data/numbers.json` is built from these fragments and is not edited by hand.
- Writing style: no em dash (U+2014); no slogans, punchlines or three-part lists for rhythm. Each sentence states what is the case: who, what, how much, from which source.

## superpowers

- Worktree directory: `.claude/worktrees/`. In `finishing-a-development-branch`, choose "Push and create a Pull Request", never the local merge into `main`. The draft PR exists already, so push and run `gh pr ready <number>` instead of creating a second PR. Plans stay in `docs/superpowers/plans/`; link the plan in the PR description.
