#!/usr/bin/env python3
"""Move a Claude Code session to another launch directory, so `claude --resume` finds it there.

    session_move.py SESSION_ID NEW_DIR [--dry-run] [--pid PID | --closed]
    session_move.py SESSION_ID [NEW_DIR] --finish

Use it when a session was started from the wrong directory. It works from inside the
session being moved (the usual case) and on a session that is already closed.

What it does:
  1. Finds the transcript under ~/.claude/projects/<old project>/ and backs it up.
  2. Rewrites the launch directory recorded on each line (the top-level "cwd").
  3. Puts the transcript and the session's folder under ~/.claude/projects/<new project>/.
  4. Points the session's newest /wrap record at the new directory, if it has one.
  5. If the session is still running: leaves two symlinks at the old location so it keeps
     writing to the moved file, and starts a detached watcher. The watcher waits for the
     session's process to exit, fixes the lines written meanwhile and removes the symlinks.

Afterwards close the session and resume it with:  cd NEW_DIR && claude --resume SESSION_ID

--finish does the watcher's job by hand, for when it died first (a reboot, say) and the
symlinks are still there. The session must be closed.

Not touched: subagent transcripts inside the session folder, ~/.claude/file-history and
~/.claude/session-env (keyed by session id, not by directory), and memory (each launch
directory has its own; what the session saved stays with the old directory).

How the rewrite stays safe while the session is still appending: when the new directory
is no longer than the old one, each "cwd" value is overwritten in place and padded with
spaces after the closing quote, so no line changes length and the file never changes
size. When the new directory is longer, the rewrite waits until the session has exited.

Linux only (reads /proc). Written 2026-12-19, after two sessions needed moving in one day.
"""

import argparse
import collections
import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
PROJECTS = CONFIG / "projects"
SESSIONS = CONFIG / "sessions"


def slug(directory: str) -> str:
    """The project folder name Claude Code derives from a launch directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", directory)


def pair(directory: str) -> bytes:
    return b'"cwd":' + json.dumps(directory, ensure_ascii=False).encode()


def locate(line: bytes, OLD: str, NEW: str, old: bytes, new: bytes):
    """(offset of the top-level `"cwd":"OLD"`, whether the line has OLD as its cwd).

    The offset is proven by parsing: swapping the text there must change the top-level
    cwd and nothing else. The same text also occurs nested (git state) on some lines.
    """
    try:
        before = json.loads(line)
    except ValueError:
        return None, False
    if not isinstance(before, dict) or before.get("cwd") != OLD:
        return None, False
    want = dict(before)
    want["cwd"] = NEW
    start = 0
    while (i := line.find(old, start)) != -1:
        try:
            if json.loads(line[:i] + new + line[i + len(old):]) == want:
                return i, True
        except ValueError:
            pass
        start = i + 1
    return None, True


def fits(OLD: str, NEW: str) -> bool:
    return len(pair(NEW)) <= len(pair(OLD))


def patch_in_place(path: Path, OLD: str, NEW: str) -> tuple[int, int]:
    """Rewrite cwd without changing any line's length. Safe while the session appends.
    Returns (lines changed, lines that have OLD but could not be matched)."""
    old = pair(OLD)
    new = pair(NEW) + b" " * (len(old) - len(pair(NEW)))
    if len(new) != len(old):
        raise ValueError("new directory is longer than the old one")
    data = path.read_bytes()
    end = data.rfind(b"\n") + 1
    pos, edits, unmatched = 0, [], 0
    while pos < end:
        nl = data.index(b"\n", pos)
        hit, has_old = locate(data[pos:nl], OLD, NEW, old, new)
        if hit is not None:
            edits.append(pos + hit)
        elif has_old:
            unmatched += 1
        pos = nl + 1
    changed = 0
    fd = os.open(path, os.O_RDWR)
    try:
        for off in edits:
            if os.pread(fd, len(old), off) == old:
                os.pwrite(fd, new, off)
                changed += 1
        os.fsync(fd)
    finally:
        os.close(fd)
    return changed, unmatched


def rewrite_whole(path: Path, OLD: str, NEW: str) -> tuple[int, int]:
    """Rewrite cwd into a new file and swap it in. Only for a transcript nobody is writing."""
    old, new = pair(OLD), pair(NEW)
    for _ in range(5):
        st = path.stat()
        data = path.read_bytes()
        if len(data) != st.st_size or (data and not data.endswith(b"\n")):
            time.sleep(1)
            continue
        out, changed, unmatched = [], 0, 0
        for line in data.split(b"\n")[:-1]:
            hit, has_old = locate(line, OLD, NEW, old, new)
            if hit is not None:
                line = line[:hit] + new + line[hit + len(old):]
                changed += 1
            elif has_old:
                unmatched += 1
            out.append(line)
        tmp = path.with_name(path.name + ".rewrite")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, st.st_mode & 0o777)
        with os.fdopen(fd, "wb") as f:
            f.write(b"".join(line + b"\n" for line in out))
            f.flush()
            os.fsync(f.fileno())
        now = path.stat()
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            os.unlink(tmp)  # someone wrote to it meanwhile; start over
            time.sleep(1)
            continue
        os.replace(tmp, path)
        return changed, unmatched
    raise RuntimeError("the transcript kept changing; nothing rewritten")


def cwd_counts(path: Path) -> collections.Counter:
    counts: collections.Counter = collections.Counter()
    with open(path, "rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                break
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and isinstance(rec.get("cwd"), str):
                counts[rec["cwd"]] += 1
    return counts


def verify(bak: Path, path: Path, OLD: str, NEW: str) -> tuple[int, int]:
    """Every backed-up line must still be there, differing at most in its top-level cwd."""

    def load(p):
        with open(p, "rb") as f:
            return [json.loads(line) for line in f if line.endswith(b"\n")]

    was, now = load(bak), load(path)
    if len(now) < len(was):
        raise RuntimeError("the moved transcript has fewer lines than the backup")
    for n, (a, b) in enumerate(zip(now, was), 1):
        if isinstance(a, dict) and isinstance(b, dict):
            a, b = dict(a), dict(b)
            ca, cb = a.pop("cwd", None), b.pop("cwd", None)
            if not ((ca, cb) == (NEW, OLD) or ca == cb):
                raise RuntimeError(f"line {n}: unexpected cwd {cb!r} -> {ca!r}")
        if a != b:
            raise RuntimeError(f"line {n} differs from the backup beyond cwd")
    return len(was), len(now) - len(was)


def start_tick(pid: str):
    """A process's start time in clock ticks: constant for its life, different if the pid is reused."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def live_process(sid: str):
    """pid of the running Claude Code process that owns this session, from its registry."""
    for f in SESSIONS.glob("*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or d.get("sessionId") != sid:
            continue
        pid = str(d.get("pid") or f.stem)
        tick = start_tick(pid)
        if tick is None or (d.get("procStart") and str(d["procStart"]) != tick):
            continue
        return pid
    return None


def find(prefix: str) -> tuple[list[Path], list[Path]]:
    """Transcripts whose id starts with prefix: (real files, symlinks left by a move)."""
    hits = sorted(PROJECTS.glob(f"*/{prefix}*.jsonl"))
    return [p for p in hits if not p.is_symlink()], [p for p in hits if p.is_symlink()]


def repoint_wrap(sid: str, OLD: str, NEW: str) -> str:
    """Append a copy of the session's newest /wrap record with the new directory."""
    rec_py = Path(__file__).resolve().with_name("record.py")
    if not rec_py.exists():
        return "no record.py next to this script; wrap log not checked"
    sys.dont_write_bytecode = True  # no __pycache__ in the skill folder
    spec = importlib.util.spec_from_file_location("wrap_record", rec_py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    recs = mod.load()
    mine = [r for r in recs if r.get("session") == sid]
    if not mine:
        return "no wrap record for this session"
    latest = mine[-1]
    if latest.get("cwd") != OLD:
        return f"newest wrap record already points at {latest.get('cwd')}"
    if latest.get("host") != socket.gethostname():
        return f"newest wrap record is from host {latest.get('host')}; left alone"
    rec = dict(latest, ts=mod.now(), cwd=NEW)
    if not any(r["session"] == sid for r in mod.open_items(recs)):
        rec["next"] = rec["due"] = None  # its next step was closed; don't reopen it
    mod.append(rec)
    return f"wrap record now points at {NEW}"


def finish(sid: str, OLD: str, NEW: str, src: Path, dst: Path, say) -> None:
    """After the session has exited: fix the lines it wrote since the move, drop the symlinks."""
    dj = dst / f"{sid}.jsonl"
    try:
        changed, unmatched = (patch_in_place if fits(OLD, NEW) else rewrite_whole)(dj, OLD, NEW)
        say(f"rewrote the launch directory on {changed} more lines ({unmatched} unmatched)")
        say(f"launch directories recorded now: {dict(cwd_counts(dj))}")
    except Exception as e:  # the transcript already lives in the new place; leave it as it is
        say(f"launch directory rewrite skipped: {e!r}")
    for name in (f"{sid}.jsonl", sid):
        link, target = src / name, dst / name
        if link.is_symlink() and os.readlink(link) == str(target):
            link.unlink()
            say(f"removed symlink {link}")
        elif link.is_symlink() or link.exists():
            say(f"left alone, not the expected symlink: {link}")


def watch(pid: str, tick: str, sid: str, OLD: str, NEW: str, src: Path, dst: Path, log: Path) -> None:
    """Detach from the session (it is about to exit) and run finish() once it has."""
    sys.stdout.flush()
    sys.stderr.flush()
    child = os.fork()
    if child:
        os.waitpid(child, 0)
        return
    os.setsid()
    if os.fork():
        os._exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)

    def say(msg):
        try:
            with open(log, "a") as f:
                f.write(time.strftime("%F %T ") + msg + "\n")
        except OSError:
            pass  # the log is a convenience; its folder may be gone by then

    try:
        say(f"waiting for process {pid} to exit")
        while start_tick(pid) == tick:
            time.sleep(2)
        time.sleep(3)
        finish(sid, OLD, NEW, src, dst, say)
        say("done")
    finally:
        os._exit(0)


def finish_by_hand(sid_prefix: str, new_dir) -> int:
    real, links = find(sid_prefix)
    if len(real) != 1 or not links:
        print(f"need one moved transcript and its leftover symlink; found {len(real)} and {len(links)}", file=sys.stderr)
        return 1
    dj = real[0]
    sid, dst = dj.stem, dj.parent
    links = [p for p in links if p.stem == sid and os.readlink(p) == str(dj)]
    if len(links) != 1:
        print("no leftover symlink points at that transcript", file=sys.stderr)
        return 1
    src = links[0].parent
    if live_process(sid):
        print("the session is still running; close it first", file=sys.stderr)
        return 1
    counts = cwd_counts(dj)
    old = [c for c in counts if slug(c) == src.name]
    new = [str(Path(new_dir).expanduser().resolve())] if new_dir else [c for c in counts if slug(c) == dst.name]
    if len(new) == 1 and slug(new[0]) != dst.name:
        print(f"{new[0]} does not belong to {dst}", file=sys.stderr)
        return 1
    if len(old) == 1 and len(new) == 1:
        finish(sid, old[0], new[0], src, dst, print)
        return 0
    if old:
        print("lines still carry the old launch directory and the new one is not known; "
              "pass NEW_DIR to rewrite them. Removing the symlinks only.")
    for name in (f"{sid}.jsonl", sid):
        link = src / name
        if link.is_symlink() and os.readlink(link) == str(dst / name):
            link.unlink()
            print(f"removed symlink {link}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="session id (the first 8 or more characters are enough)")
    ap.add_argument("new_dir", nargs="?", help="the directory the session should have been started from")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen and change nothing")
    ap.add_argument("--pid", help="process id of the running session, if the registry lookup misses it")
    ap.add_argument("--closed", action="store_true", help="the session is not running, even if its transcript is fresh")
    ap.add_argument("--finish", action="store_true", help="clean up after a move whose watcher never ran")
    args = ap.parse_args()

    if len(args.session) < 8:
        ap.error("session id needs at least 8 characters")
    if args.finish:
        return finish_by_hand(args.session, args.new_dir)
    if not args.new_dir:
        ap.error("NEW_DIR is required")

    real, links = find(args.session)
    if links:
        print(f"a move of this session is already under way (symlink at {links[0]}).\n"
              "Close the session and its watcher finishes the job; if the watcher is gone, run with --finish.",
              file=sys.stderr)
        return 1
    if len(real) != 1:
        print(f"expected one transcript matching {args.session}, found {len(real)}: {[str(p) for p in real]}", file=sys.stderr)
        return 1
    sj = real[0]
    sid, src = sj.stem, sj.parent
    sd = src / sid

    new_path = Path(args.new_dir).expanduser()
    if not new_path.is_dir():
        print(f"not a directory: {new_path}", file=sys.stderr)
        return 1
    NEW = str(new_path.resolve())
    dst = PROJECTS / slug(NEW)
    dj, dd = dst / sj.name, dst / sid

    counts = cwd_counts(sj)
    matching = [c for c in counts if slug(c) == src.name]
    if len(matching) == 1:
        OLD = matching[0]
    elif len(counts) == 1:
        OLD = next(iter(counts))
    else:
        print(f"cannot tell the launch directory from the transcript: {dict(counts)}", file=sys.stderr)
        return 1
    if OLD == NEW or src == dst:
        print(f"the session already belongs to {NEW}", file=sys.stderr)
        return 1
    if dj.exists() or dj.is_symlink() or dd.exists() or dd.is_symlink():
        print(f"{dst} already has this session", file=sys.stderr)
        return 1

    pid = args.pid or (None if args.closed else live_process(sid))
    tick = start_tick(pid) if pid else None
    if pid and tick is None:
        print(f"no process {pid}", file=sys.stderr)
        return 1
    age = time.time() - sj.stat().st_mtime
    if not pid and not args.closed and age < 120:
        print(f"the transcript was written {age:.0f}s ago but no running session was found in {SESSIONS}.\n"
              "If the session is open, pass --pid; if it is closed, pass --closed.", file=sys.stderr)
        return 1
    rewrite_now = fits(OLD, NEW) or not pid

    print(f"session    {sid}" + (f"  (running, pid {pid})" if pid else "  (closed)"))
    print(f"from       {OLD}\n           {src}")
    print(f"to         {NEW}\n           {dst}")
    print(f"recorded   {counts[OLD]} lines carry the old launch directory"
          + ("" if rewrite_now else "; they are rewritten after the session exits (the new path is longer)"))
    if args.dry_run:
        print("dry run: nothing changed")
        return 0

    dst.mkdir(mode=0o700, parents=True, exist_ok=True)
    if src.stat().st_dev != dst.stat().st_dev:
        print("the two project folders are on different filesystems; not handled", file=sys.stderr)
        return 1
    work = Path(tempfile.gettempdir()) / "claude-session-move"
    work.mkdir(mode=0o700, exist_ok=True)
    bak = work / f"{sid}.before-move.jsonl"
    shutil.copy2(sj, bak)

    if rewrite_now:
        changed, unmatched = (patch_in_place if fits(OLD, NEW) else rewrite_whole)(sj, OLD, NEW)
        print(f"rewrote    {changed} lines" + (f"; {unmatched} could not be matched and keep the old value" if unmatched else ""))

    if pid:
        os.link(sj, dj)  # the same file, now also named under the new project
        tmp = sj.with_name(sj.name + ".movelink")
        os.symlink(dj, tmp)
        os.replace(tmp, sj)  # the old name becomes a symlink in one step
        if sd.is_dir() and not sd.is_symlink():
            os.rename(sd, dd)
            os.symlink(dd, sd)
    else:
        os.rename(sj, dj)
        if sd.is_dir() and not sd.is_symlink():
            os.rename(sd, dd)

    same, appended = verify(bak, dj, OLD, NEW)
    print(f"verified   all {same} backed-up lines are intact apart from the launch directory; {appended} appended since")
    print(f"backup     {bak}  (temporary)")
    try:
        print(f"wrap       {repoint_wrap(sid, OLD, NEW)}")
    except Exception as e:
        print(f"wrap       not updated: {e!r}")

    if pid:
        log = work / f"{sid}.log"
        watch(pid, tick, sid, OLD, NEW, src, dst, log)
        print(f"watcher    started; when the session exits it fixes the last lines and removes the two symlinks in\n"
              f"           {src}\n           log: {log}")
        print("\nClose the session, then resume it with:")
    else:
        print("\nResume it with:")
    print(f"  cd {shlex.quote(NEW)} && claude --resume {sid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
