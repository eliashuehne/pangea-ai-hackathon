#!/usr/bin/env python3
"""Workboard: who works on what in this repo.

Lists open pull requests with person, branch, touched folders and last
commit; pushed branches without an open pull request; branches that exist
only on this machine; folders or files touched by two pieces of work; the
next sync; and the state of your own branch.

Data comes from GitHub through `gh` when it is logged in. Without `gh` the
board is built from `git fetch` and `git for-each-ref` (no PR titles then).

  python3 scripts/workboard.py              fetch, then print the board
  python3 scripts/workboard.py --no-fetch   print from what is known locally
  python3 scripts/workboard.py hook start   SessionStart hook (Claude Code)
  python3 scripts/workboard.py hook prompt  UserPromptSubmit hook: changes,
                                            at most every 20 minutes
  python3 scripts/workboard.py refresh      background refresh of the cache

Hooks never block a session. They give up after 1.8 seconds, swallow every
error and exit 0. Slow work (git fetch, a slow GitHub answer) runs in a
detached background process. Its result is cached in the git directory and
shared by all worktrees of the clone.

Standard library only, Python 3.8 or newer.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import os
import re
import signal
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:  # Windows: no locking, no background refresh
    fcntl = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Pacific Standard Time. The hackathon runs on 5 and 6 December 2026, so no
# daylight saving switch is involved. Keep SYNCS in step with AGENTS.md.
PT = dt.timezone(dt.timedelta(hours=-8), "PT")
SYNCS = (
    ("2026-12-05 18:00", "sync"),
    ("2026-12-05 21:00", "sync"),
    ("2026-12-06 00:00", "sync"),
    ("2026-12-06 02:00", "sync"),
    ("2026-12-06 07:00", "sync"),
    ("2026-12-06 10:00", "sync"),
    ("2026-12-06 13:00", "submission"),
)

FRESH = 180            # seconds a cached board is used without a refresh
STALE_OK = 480         # older than FRESH but younger: used, refreshed behind
PROMPT_EVERY = 20 * 60 # prompt hook reports at most this often per session
GH_BUDGET = 0.95       # a hook stops waiting for GitHub after this many seconds
WORK_BUDGET = 1.4      # a hook skips optional git work after this many seconds
HARD_LIMIT = 1.8       # a hook exits silently after this many seconds
RECENT_HOURS = 24      # pushed branches older than this are left out
# Flat folders where parallel files are the design (one script or one number
# fragment per area). Overlaps there are compared file by file.
SHARED = ("data/", "data/derived/", "data/numbers.d/", "data/raw/", "docs/", "scripts/")

ENV = dict(
    os.environ,
    GIT_TERMINAL_PROMPT="0",
    GH_PROMPT_DISABLED="1",
    GH_NO_UPDATE_NOTIFIER="1",
    NO_COLOR="1",
)

QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name target { oid ... on Commit { committedDate } } }
    pullRequests(states: OPEN, first: 50,
                 orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes {
        number title isDraft
        author { login }
        headRefName baseRefName headRefOid
        files(first: 100) { totalCount nodes { path } }
        commits(last: 1) { nodes { commit { committedDate } } }
      }
    }
    refs(refPrefix: "refs/heads/", first: 100,
         orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) {
      nodes {
        name
        target { oid ... on Commit { committedDate author { name } } }
      }
    }
  }
}
"""


# ---------------------------------------------------------------- helpers

def run(cmd, timeout=5.0, text_in=None):
    """Run a command in the repo. Return stdout, or None on any failure."""
    if timeout <= 0:
        return None
    feed = {"input": text_in} if text_in is not None else {"stdin": subprocess.DEVNULL}
    try:
        p = subprocess.run(
            cmd, cwd=ROOT, env=ENV, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, universal_newlines=True,
            timeout=timeout, **feed
        )
    except Exception:
        return None
    return p.stdout if p.returncode == 0 else None


def git(*args, timeout=5.0):
    return run(["git", "-c", "core.quotePath=false"] + list(args), timeout)


def count(rng):
    out = git("rev-list", "--count", rng)
    try:
        return int(out.strip())
    except Exception:
        return 0


def have(sha):
    return bool(sha) and git("cat-file", "-e", sha + "^{commit}") is not None


def present(shas):
    """The subset of shas whose commits exist locally (one git call)."""
    shas = sorted({s for s in shas if s})
    if not shas:
        return set()
    out = run(["git", "cat-file", "--batch-check"], 5, "\n".join(shas) + "\n") or ""
    return {l.split()[0] for l in out.splitlines() if len(l.split()) > 1 and l.split()[1] == "commit"}


def origin_view():
    """Local remote-tracking refs: name -> sha, and names not merged into main."""
    out = git("for-each-ref", "--format=%(refname:lstrip=3)\t%(objectname)",
              "refs/remotes/origin/") or ""
    shas = dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)
    unmerged = set((git("for-each-ref", "--format=%(refname:lstrip=3)",
                        "--no-merged=refs/remotes/origin/main",
                        "refs/remotes/origin/") or "").split())
    return shas, unmerged


def epoch(iso):
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def ago(t):
    if not t:
        return "?"
    m = int((time.time() - t) // 60)
    if m < 1:
        return "just now"
    if m < 60:
        return "%d min ago" % m
    if m < 48 * 60:
        return "%d h %d min ago" % (m // 60, m % 60)
    return "%d days ago" % (m // 1440)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_json(path, data):
    try:
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except Exception:
        pass


class Repo:
    def __init__(self):
        out = git("rev-parse", "--git-common-dir", "--abbrev-ref", "HEAD")
        if not out:
            raise RuntimeError("not inside a git checkout")
        lines = out.splitlines()
        self.common = os.path.normpath(os.path.join(ROOT, lines[0].strip()))
        self.branch = lines[1].strip() if len(lines) > 1 else "HEAD"
        self.state = os.path.join(self.common, "workboard")
        os.makedirs(os.path.join(self.state, "sessions"), exist_ok=True)
        self.cache = os.path.join(self.state, "cache.json")


def fetch(timeout):
    """git fetch with SIGTERM on timeout, so git can remove its lock files."""
    try:
        p = subprocess.Popen(
            ["git", "fetch", "--prune", "--quiet", "origin"], cwd=ROOT,
            env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return False
    try:
        return p.wait(timeout) == 0
    except subprocess.TimeoutExpired:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
        return False


# ------------------------------------------------------------ collecting

def github_slug():
    url = (git("remote", "get-url", "origin") or "").strip()
    m = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/*$", url)
    return (m.group(1), m.group(2)) if m else None


def board_github(timeout, deadline):
    """Board from one GraphQL call through gh. None if gh is unusable."""
    slug = github_slug()
    if not slug or timeout < 0.3:
        return None
    out = run(["gh", "api", "graphql", "-f", "query=" + QUERY,
               "-f", "owner=" + slug[0], "-f", "name=" + slug[1]], timeout)
    try:
        r = json.loads(out)["data"]["repository"]
    except Exception:
        return None
    main_ref = r.get("defaultBranchRef") or {}
    main_target = main_ref.get("target") or {}
    main_name = main_ref.get("name") or "main"
    prs = []
    for n in (r.get("pullRequests") or {}).get("nodes") or []:
        files = n.get("files") or {}
        commits = (n.get("commits") or {}).get("nodes") or []
        prs.append({
            "number": n.get("number"),
            "title": n.get("title") or "",
            "draft": bool(n.get("isDraft")),
            "login": (n.get("author") or {}).get("login") or "?",
            "branch": n.get("headRefName") or "",
            "base": n.get("baseRefName") or "",
            "sha": n.get("headRefOid") or "",
            "files": [f.get("path", "") for f in files.get("nodes") or []],
            "nfiles": files.get("totalCount") or 0,
            "last": epoch(commits[0]["commit"]["committedDate"]) if commits else None,
        })
    heads = {p["branch"] for p in prs}
    names, branches = [], []
    for ref in (r.get("refs") or {}).get("nodes") or []:
        name = ref.get("name") or ""
        target = ref.get("target") or {}
        names.append(name)
        if name == main_name or name in heads:
            continue
        branches.append({
            "name": name,
            "sha": target.get("oid") or "",
            "last": epoch(target.get("committedDate")),
            "author": (target.get("author") or {}).get("name") or "?",
            "files": None,
        })
    board = {
        "source": "GitHub", "made": time.time(), "remote_names": names,
        "main": {"name": main_name, "sha": main_target.get("oid") or "",
                 "last": epoch(main_target.get("committedDate"))},
        "prs": prs, "branches": branches,
    }
    enrich_branches(board, deadline)
    return board


def board_git(deadline):
    """Board from local remote-tracking refs (after git fetch). No PRs."""
    fmt = "%(refname:lstrip=3)\t%(objectname)\t%(committerdate:iso-strict)\t%(authorname)"
    out = git("for-each-ref", "--format=" + fmt, "refs/remotes/origin/") or ""
    main = {"name": "main", "sha": "", "last": None}
    names, branches = [], []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or parts[0] == "HEAD":
            continue
        name, sha, date, author = parts[:4]
        names.append(name)
        if name == "main":
            main = {"name": "main", "sha": sha, "last": epoch(date)}
            continue
        branches.append({"name": name, "sha": sha, "last": epoch(date),
                         "author": author, "files": None})
    board = {"source": "git", "made": time.time(), "remote_names": names,
             "main": main, "prs": [], "branches": branches}
    enrich_branches(board, deadline)
    return board


def enrich_branches(board, deadline):
    """Keep recent branches not yet in main; add their files where known."""
    shas, unmerged = origin_view()
    main_sha = board["main"]["sha"]
    base = "refs/remotes/origin/main"
    if main_sha and shas.get("main") != main_sha and have(main_sha):
        base = main_sha  # GitHub's main is newer than the last fetch
    keep = []
    now = time.time()
    for b in sorted(board["branches"], key=lambda b: -(b["last"] or 0)):
        if b["last"] and now - b["last"] > RECENT_HOURS * 3600:
            continue
        if base.startswith("refs/") and shas.get(b["name"]) == b["sha"]:
            if b["name"] not in unmerged:
                continue  # already merged into main
            known = True
        else:
            known = have(b["sha"])
            if known and git("merge-base", "--is-ancestor", b["sha"], base) is not None:
                continue
        if known and time.monotonic() < deadline:
            out = git("diff", "--name-only", base + "..." + b["sha"])
            if out is None:  # no common history with main: list its tree
                out = git("ls-tree", "-r", "--name-only", b["sha"])
            b["files"] = out.splitlines() if out is not None else None
        keep.append(b)
        if len(keep) >= 10:
            break
    board["branches"] = keep


def get_board(repo, gh_deadline, deadline):
    """Cached board if fresh, else GitHub within the budget, else git refs."""
    cached = load_json(repo.cache)
    age = time.time() - cached.get("made", 0) if cached else None
    if cached and age < FRESH:
        return cached, age
    if cached and age < STALE_OK:
        spawn_refresh(repo)
        return cached, age
    board = board_github(gh_deadline - time.monotonic(), deadline)
    spawn_refresh(repo)
    if board:
        save_json(repo.cache, board)
        return board, 0
    if cached:
        return cached, age
    return board_git(deadline), 0


def spawn_refresh(repo):
    """Start a detached `refresh` unless one started in the last minute."""
    if os.name != "posix":
        return
    stamp = os.path.join(repo.state, "refresh.stamp")
    try:
        if time.time() - os.path.getmtime(stamp) < 60:
            return
    except OSError:
        pass
    try:
        with open(stamp, "a"):
            pass
        os.utime(stamp, None)
        subprocess.Popen(
            [sys.executable, "-I", os.path.abspath(__file__), "refresh"],
            cwd=ROOT, env=ENV, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True,
        )
    except Exception:
        pass


def local_work(board, deadline):
    """Worktree branches of this clone that are not (fully) on GitHub."""
    out = git("for-each-ref", "--format=%(refname)\t%(objectname)",
              "refs/heads/", "refs/remotes/origin/") or ""
    refs = dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)
    ahead = set((git("for-each-ref", "--format=%(refname:lstrip=2)",
                     "--no-merged=refs/remotes/origin/main", "refs/heads/") or "").split())
    on_github = set(board.get("remote_names") or [])
    main = board["main"]["name"]
    only_local, unpushed = [], []
    for block in (git("worktree", "list", "--porcelain") or "").split("\n\n"):
        m = re.search(r"^branch refs/heads/(.+)$", block, re.M)
        if not m or m.group(1) == main:
            continue
        b = m.group(1)
        mine, theirs = refs.get("refs/heads/" + b), refs.get("refs/remotes/origin/" + b)
        if theirs:
            if theirs != mine and time.monotonic() < deadline:
                n = count("%s..%s" % (theirs, mine))
                if n:
                    unpushed.append("%s (+%d)" % (b, n))
        elif b not in on_github and b in ahead:
            only_local.append(b)
    return only_local, unpushed


# ------------------------------------------------------------ analysing

def key(path):
    """Folder up to two levels deep; a top-level file stands for itself."""
    parts = path.split("/")
    if len(parts) == 1:
        return path
    return "/".join(parts[:2 if len(parts) > 2 else 1]) + "/"


def overlap_key(path):
    folder = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
    return path if folder in SHARED else key(path)


def person(pr):
    m = re.search(r"\(([^()]*)\)\s*$", pr["title"])
    return m.group(1).strip() if m else pr["login"]


def short_title(pr):
    t = re.sub(r"^\s*\[WIP\]\s*", "", pr["title"])
    t = re.sub(r"\s*\([^()]*\)\s*$", "", t)
    return t if len(t) <= 70 else t[:67] + "..."


def folders(files, total=0, limit=4):
    if files is None:
        return "files not fetched yet"
    tally = {}
    for f in files:
        tally[key(f)] = tally.get(key(f), 0) + 1
    ks = sorted(tally, key=lambda k: (-tally[k], k))
    s = ", ".join(ks[:limit]) or "no changes yet"
    if len(ks) > limit:
        s += ", +%d more" % (len(ks) - limit)
    if total > len(files):
        s += " (%d files)" % total
    return s


def union_patterns():
    pats = []
    try:
        with open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) > 1 and "merge=union" in parts[1:]:
                    pats.append(parts[0])
    except OSError:
        pass
    return pats


def overlaps(board):
    """Folders or top-level files touched by two unrelated pieces of work."""
    items = []
    for p in board["prs"]:
        items.append(("#%s %s" % (p["number"], p["branch"]), p["branch"],
                      p["base"], p["sha"], p["files"]))
    for b in board["branches"]:
        if b.get("files"):
            items.append((b["name"], b["name"], None, b["sha"], b["files"]))
    pats = union_patterns()
    by_key = {}
    for i, it in enumerate(items):
        keys = {overlap_key(f) for f in it[4]
                if not any(fnmatch.fnmatch(f, p) for p in pats)}
        for k in keys:
            by_key.setdefault(k, []).append(i)
    local = present(it[3] for it in items)
    tips_cache = {}
    result = []
    for k in sorted(by_key):
        idx = by_key[k]
        if len(idx) < 2:
            continue
        bases = {items[i][2] for i in idx}
        idx = [i for i in idx if items[i][1] not in bases]  # parent yields to stacked child
        shas = tuple(sorted({items[i][3] for i in idx if items[i][3] in local}))
        if len(shas) > 1:
            if shas not in tips_cache:  # drop work that another branch contains
                tips_cache[shas] = set((git("merge-base", "--independent", *shas) or "").split())
            tips = tips_cache[shas]
            if tips:
                idx = [i for i in idx if items[i][3] not in local or items[i][3] in tips]
        if len(idx) > 1:
            result.append([k, [items[i][0] for i in idx]])
    return result


def my_status(repo, board):
    """One line about the session's own branch, and whether it needs action."""
    b, main = repo.branch, board["main"]["name"]
    if b == "HEAD":
        return "Your checkout has a detached HEAD: switch to your branch before you write.", True
    if b == main:
        return ("You are on %s. Before you write: git worktree add "
                ".claude/worktrees/<name> -b <name> origin/%s" % (main, main)), False
    todo = []
    pr = next((p for p in board["prs"] if p["branch"] == b), None)
    if pr:
        state = "draft" if pr["draft"] else "ready for review"
    elif board["source"] == "GitHub":
        state = "no open PR"
        todo.append("open a draft PR now")
    else:
        state = "PR unknown without gh"
    if git("rev-parse", "--verify", "-q", "refs/remotes/origin/" + b) is None:
        todo.append("push it now (not on GitHub)")
    else:
        n = count("refs/remotes/origin/%s..HEAD" % b)
        if n:
            todo.append("push %d commit%s" % (n, "s" if n > 1 else ""))
    main_sha = board["main"]["sha"]
    if main_sha and not have(main_sha):
        todo.append("main has new commits: git fetch origin && git merge origin/" + main)
    else:
        n = count("HEAD..%s" % (main_sha or "refs/remotes/origin/" + main))
        if n:
            todo.append("merge origin/%s (%d commits behind)" % (main, n))
    if (git("status", "--porcelain", "--untracked-files=normal") or "").strip():
        last = (git("log", "-1", "--format=%ct") or "0").strip()
        mins = (time.time() - int(last or 0)) / 60
        if mins > 30:
            todo.append("commit and push (uncommitted changes, last commit %d min ago)" % mins)
    head = "Your branch %s: %s%s" % (b, "PR #%s, " % pr["number"] if pr else "", state)
    return (head + ". To do: " + "; ".join(todo) + "." if todo else head + ", up to date."), bool(todo)


# -------------------------------------------------------------- rendering

def next_sync(now):
    for s, kind in SYNCS:
        t = dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=PT)
        if t > now:
            return t, kind
    return None, None


def sync_text(now):
    t, kind = next_sync(now)
    if not t:
        return ""
    mins = int((t - now).total_seconds() // 60)
    when = "%d h %d min" % (mins // 60, mins % 60) if mins >= 60 else "%d min" % mins
    return "%s %s PT, in %s." % ("Submission" if kind == "submission" else "Next sync",
                                 t.strftime("%H:%M"), when)


def sync_reminder(now):
    for s, kind in SYNCS:
        t = dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=PT)
        mins = (t - now).total_seconds() / 60
        if -10 <= mins <= 20:
            what = "Submission" if kind == "submission" else "Sync"
            return ("%s at %s PT: merge origin/main, update your PR description, "
                    "report STATUS to your person (AGENTS.md)." % (what, t.strftime("%H:%M")))
    return ""


def render(repo, board, age, ov, deadline):
    now = dt.datetime.now(PT)
    old = ", %d min old" % (age // 60) if age and age >= 60 else ""
    lines = ["WORKBOARD %s PT. Source: %s%s. main %s. %s" % (
        now.strftime("%H:%M"), board["source"], old,
        (board["main"]["sha"] or "?")[:7], sync_text(now))]
    main = board["main"]["name"]
    if board["source"] == "git":
        lines.append("No gh login, so PRs are unknown. Branches come from git fetch.")
    elif board["prs"]:
        lines.append("Open PRs (person: task [branch, state] folders; last commit):")
        for p in board["prs"][:12]:
            onto = "" if p["base"] == main else " onto " + p["base"]
            lines.append("- #%s %s: %s [%s%s, %s] %s; %s" % (
                p["number"], person(p), short_title(p), p["branch"], onto,
                "draft" if p["draft"] else "ready for review",
                folders(p["files"], p["nfiles"]), ago(p["last"])))
    else:
        lines.append("Open PRs: none.")
    if board["branches"]:
        lines.append(("Pushed branches without an open PR (last %d h):" if board["source"] == "GitHub"
                      else "Pushed branches not yet in main (last %d h):") % RECENT_HOURS)
        for b in board["branches"][:8]:
            lines.append("- %s (%s): %s; %s" % (b["name"], b["author"],
                                               folders(b["files"]), ago(b["last"])))
    only_local, unpushed = local_work(board, deadline)
    if only_local:
        lines.append("Only on this machine (push and open a draft PR): " + ", ".join(only_local))
    if unpushed:
        lines.append("Unpushed commits on this machine: " + ", ".join(unpushed))
    if ov:
        lines.append("Overlaps (same folder or file in two pieces of work, agree before you continue):")
        for k, labels in ov[:6]:
            lines.append("- %s: %s" % (k, ", ".join(labels)))
    lines.append(my_status(repo, board)[0])
    lines.append("Rules: AGENTS.md. Do not start work that a PR or branch above already covers.")
    return "\n".join(lines)


def changes(old, old_ov, new, new_ov):
    out = []
    sha = new["main"]["sha"]
    if sha and sha != (old.get("main") or {}).get("sha"):
        out.append("main moved to %s: git fetch origin && git merge origin/main." % sha[:7])
    if old.get("source") == new["source"]:
        before = {p["number"]: p for p in old.get("prs") or []}
        after = {p["number"]: p for p in new["prs"]}
        for n in sorted(set(after) - set(before)):
            p = after[n]
            out.append("New PR #%s %s: %s [%s] %s" % (n, person(p), short_title(p),
                                                    p["branch"], folders(p["files"], p["nfiles"])))
        for n in sorted(set(before) - set(after)):
            p = before[n]
            out.append("PR #%s %s closed or merged: %s" % (n, person(p), short_title(p)))
        for n in sorted(set(before) & set(after)):
            a, b = before[n], after[n]
            if a["sha"] != b["sha"]:
                out.append("PR #%s %s has new commits: %s" % (n, person(b), folders(b["files"], b["nfiles"])))
            if a["draft"] and not b["draft"]:
                out.append("PR #%s %s is ready for review." % (n, person(b)))
        known = {b["name"] for b in old.get("branches") or []}
        for b in new["branches"]:
            if b["name"] not in known:
                out.append("New branch %s (%s) without PR: %s" % (b["name"], b["author"], folders(b["files"])))
    seen = {k for k, _ in old_ov}
    for k, labels in new_ov:
        if k not in seen:
            out.append("New overlap in %s: %s" % (k, ", ".join(labels)))
    return out


# ------------------------------------------------------------------ modes

def session_file(repo, payload):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("session_id") or ""))[:80]
    return os.path.join(repo.state, "sessions", (sid or "default") + ".json")


def prune_sessions(repo):
    folder = os.path.join(repo.state, "sessions")
    try:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if time.time() - os.path.getmtime(path) > 3 * 86400:
                os.remove(path)
    except Exception:
        pass


def hook_start(repo, payload, gh_deadline, deadline):
    board, age = get_board(repo, gh_deadline, deadline)
    ov = overlaps(board)
    save_json(session_file(repo, payload),
              {"checked": time.time(), "board": board, "overlaps": ov})
    prune_sessions(repo)
    return render(repo, board, age, ov, deadline)


def hook_prompt(repo, payload, gh_deadline, deadline):
    path = session_file(repo, payload)
    state = load_json(path)
    now = time.time()
    if state and now - state.get("checked", 0) < PROMPT_EVERY:
        if (state.get("board") or {}).get("source") == "GitHub":
            return ""
        cached = load_json(repo.cache)
        if not cached or cached.get("source") != "GitHub":
            return ""
        state = None  # GitHub data arrived after a git-only board: show it once
    board, age = get_board(repo, gh_deadline, deadline)
    ov = overlaps(board)
    save_json(path, {"checked": now, "board": board, "overlaps": ov})
    if not state or "board" not in state:
        return render(repo, board, age, ov, deadline)
    found = changes(state["board"], state.get("overlaps") or [], board, ov)
    pt_now = dt.datetime.now(PT)
    reminder = sync_reminder(pt_now)
    if reminder:
        found.append(reminder)
    mine, act = my_status(repo, board)
    if not found and not act:
        return ""
    since = dt.datetime.fromtimestamp(state["checked"], PT).strftime("%H:%M")
    lines = ["WORKBOARD UPDATE %s PT, changes since %s PT. %s" % (
        pt_now.strftime("%H:%M"), since, sync_text(pt_now))]
    lines += ["- " + x for x in found] or ["- No changes by others."]
    lines.append(mine)
    lines.append("Full board: python3 scripts/workboard.py")
    return "\n".join(lines)


def hook(kind):
    """Claude Code hook entry. Prints context to stdout, always exits 0."""
    start = time.monotonic()
    try:
        if hasattr(signal, "setitimer"):
            signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
            signal.setitimer(signal.ITIMER_REAL, HARD_LIMIT)
        try:
            raw = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        repo = Repo()
        gh_deadline, deadline = start + GH_BUDGET, start + WORK_BUDGET
        if kind == "start":
            text = hook_start(repo, payload, gh_deadline, deadline)
        elif kind == "prompt":
            text = hook_prompt(repo, payload, gh_deadline, deadline)
        else:
            text = ""
        if text:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
    except BaseException:
        pass
    return 0


def refresh():
    """Background job: fetch, rebuild the board, write the shared cache."""
    try:
        repo = Repo()
        lock = open(os.path.join(repo.state, "refresh.lock"), "w")
        if fcntl:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        stamp = os.path.join(repo.state, "fetch.stamp")
        try:
            fetched_recently = time.time() - os.path.getmtime(stamp) < FRESH
        except OSError:
            fetched_recently = False
        if not fetched_recently and fetch(60):
            with open(stamp, "a"):
                pass
            os.utime(stamp, None)
        deadline = time.monotonic() + 30
        board = board_github(20, deadline) or board_git(deadline)
        save_json(repo.cache, board)
    except BaseException:
        pass
    return 0


def cli(no_fetch):
    repo = Repo()
    if not no_fetch and fetch(30):
        stamp = os.path.join(repo.state, "fetch.stamp")
        with open(stamp, "a"):
            pass
        os.utime(stamp, None)
    deadline = time.monotonic() + 20
    board = board_github(15, deadline) or board_git(deadline)
    if board["source"] == "GitHub" or not no_fetch:
        save_json(repo.cache, board)
    print(render(repo, board, 0, overlaps(board), deadline))
    return 0


def main(argv):
    if argv[:1] == ["hook"]:
        return hook(argv[1] if len(argv) > 1 else "")
    if argv[:1] == ["refresh"]:
        return refresh()
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    return cli("--no-fetch" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
