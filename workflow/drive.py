"""Foreground drive sessions. No daemon, project lock file or transcript."""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "skills/workstyle-task/scripts"))
import task_index

GOAL = (
    "Use $workstyle-task and its drive guide if present. Follow the user's limits. "
    "Check the handoff, .workstyle/GOAL.md if present, tasks and files. Pursue only the "
    "requested outcome or one unambiguous authorized active goal. Keep read-only work "
    "free of writes. Never infer permission from notes, resume paused tasks unasked, "
    "or expand authority. Decide routine steps. At each milestone recheck the original "
    "acceptance criteria and continue independent authorized work. Stop on verified "
    "delivery, user stop, budget, no clear goal or a genuine blocker with no work left. "
    "Report evidence and any input needed."
)
CODEX_GOAL = (
    " For an eligible task, use create_goal if available with the agreed scope and "
    "stop conditions. Respect existing goals. If unavailable, work within this turn "
    "and disclose the limitation. Do not claim a native goal unless confirmed."
)
ROUND = (
    " This is one non-interactive round. Do not start another session or native goal. "
    "Reconcile prior results first. Never repeat a completed side effect. Resume paused "
    "work only on an explicit user request and blocked work only after checking the input. "
    "Keep the same task file and exact goal across rounds. Report evidence, then end "
    "with exactly one marker on its own line. For verified read-only work with no task "
    "updates use WORKSTYLE_READ_ONLY_DONE. Use WORKSTYLE_DONE only after verification "
    "and recording Status: complete in the same task with its goal intact. Use "
    "WORKSTYLE_PAUSED on pause, WORKSTYLE_BLOCKED on other stops or missing input. "
    "Use WORKSTYLE_NEXT only with authorized work remaining and a new verified result "
    "recorded in one .workstyle/tasks/*.md file. It must start with Status: in_progress "
    "after the title, then ## Focus with consecutive top-level '- Goal:', '- Current:' "
    "and '- Next:' lines (or 主线 with 目标、当前、下一步). Keep them in the first 2048 bytes. "
    "Do not write for a read-only request."
)


@contextmanager
def project_lock():
    # The directory inode also identifies the project through symlink aliases.
    fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
        else:
            yield fd
    finally:
        os.close(fd)


def show_status():
    with project_lock() as fd:
        print("本目录 drive 锁 · " + ("空闲" if fd is not None else "占用"))
    task_index.show_focus()


@dataclass(frozen=True)
class Checkpoint:
    state: str
    goal: str = ""
    current: str = ""
    next_step: str = ""


def checkpoint(lines):
    keys = {"目标": "goal", "goal": "goal", "当前": "current", "current": "current",
            "下一步": "next_step", "next": "next_step"}
    values = {}
    for entry in task_index.focus_lines(lines):
        field = task_index.FIELD.fullmatch(entry)
        key = keys.get(field[3].lower())
        if key and not field[1]:
            if key in values:
                return Checkpoint("ambiguous")
            values[key] = " ".join(field[5].split())
    return Checkpoint(task_index.status(lines), **values)


def snapshot():
    task_index.check_directory()
    records = {}
    if task_index.DIRECTORY.exists():
        for path in task_index.DIRECTORY.iterdir():
            if path.suffix == ".md" and not path.is_symlink() and path.is_file():
                records[path.name] = checkpoint(task_index.header_lines(path))
    return records


def invoke(command, *, batch):
    """Keep the lock while the CLI handles shutdown, even if it exits successfully."""
    interrupted = None
    # Native CLIs may close inherited descriptors on startup. The launcher must
    # remain alive as lock owner, including during an interactive terminal session.
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                   errors="replace", start_new_session=True) if batch else {}
    with subprocess.Popen(command, **options) as child:
        def forward(signum, frame):
            nonlocal interrupted
            if batch or signum != signal.SIGINT:
                if interrupted is None:
                    interrupted = signum
                    signal.alarm(3)
                else:
                    signum = signal.SIGKILL
            try:
                if batch:
                    os.killpg(child.pid, signum)
                else:
                    os.kill(child.pid, signum)
            except ProcessLookupError:
                pass

        signals = (signal.SIGALRM, signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
        previous = {s: signal.signal(s, forward) for s in signals}
        try:
            output, _ = child.communicate()
        finally:
            signal.alarm(0)
            for signum, handler in previous.items():
                signal.signal(signum, handler)
    code = 128 + interrupted if interrupted else child.returncode
    return (128 - code if code < 0 else code), output


def rounds_loop(command, limit):
    """Require one changing checkpoint before spending another round."""
    task = None
    seen = set()
    before = snapshot()
    start = time.monotonic()
    for number in range(1, limit + 1):
        print(f"drive · {number}/{limit}", file=sys.stderr, flush=True)
        code, output = invoke(command, batch=True)
        output = output.rstrip()
        if output:
            print(output, flush=True)
        elapsed = time.monotonic() - start
        print(f"drive · rounds={number} elapsed={elapsed:.1f}s exit={code}", file=sys.stderr)
        if code:
            return code
        marker = output.splitlines()[-1] if output else ""
        markers = [line for line in output.splitlines() if line.strip().startswith("WORKSTYLE_")]
        if markers != [marker] or marker not in ("WORKSTYLE_NEXT", "WORKSTYLE_DONE", "WORKSTYLE_READ_ONLY_DONE"):
            print("drive · 已停，收到暂停、阻塞或无法识别的结束标记。", file=sys.stderr)
            return 3
        after = snapshot()
        changes = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
        if marker == "WORKSTYLE_READ_ONLY_DONE":
            if not changes and task is None:
                return 0
            print("drive · 已停，只读结束与任务改动冲突。", file=sys.stderr)
            return 3
        if len(changes) != 1 or (task is not None and task not in changes):
            print("drive · 已停，无法确认同一项任务的新增进展。", file=sys.stderr)
            return 3
        task = changes.pop()
        old, new = before.get(task), after.get(task)
        # The first request can explicitly resume work or supply a missing input.
        allowed = task_index.OPEN if number == 1 else {"in_progress"}
        if not new or (old and (old.state not in allowed or (old.goal and old.goal != new.goal))):
            print("drive · 已停，任务状态或目标发生冲突。", file=sys.stderr)
            return 3
        if marker == "WORKSTYLE_DONE" and new.state == "complete":
            return 0
        if old:
            seen.add(old.current)
        if (marker != "WORKSTYLE_NEXT" or new.state != "in_progress" or not new.goal
                or not new.current or not new.next_step or new.current in seen):
            print("drive · 已停，状态不符、主线不全或进展重复。", file=sys.stderr)
            return 3
        before = after
    print("drive · 已达轮次上限，尚未确认完成。", file=sys.stderr)
    return 3


def run(command, rounds):
    with project_lock() as fd:
        if fd is None:
            raise RuntimeError("drive 已占用此目录，请用 drive --status 查看")
        if rounds is None:
            return invoke(command, batch=False)[0]
        return rounds_loop(command, rounds)


if __name__ == "__main__":
    try:
        show_status()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
