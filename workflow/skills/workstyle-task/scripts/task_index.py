"""Read task headers in the current project. Only --focus prints saved focus notes."""
import argparse
import json
from pathlib import Path
import re
import sys

DIRECTORY = Path(".workstyle/tasks")
HEADER = re.compile(r"(?:Status|状态)\s*[:：]\s*(in[_-]progress|blocked|paused|completed?|superseded)",
                    re.IGNORECASE | re.ASCII)
ALIASES = {"in-progress": "in_progress", "completed": "complete"}
HEADER_BYTES = 2048
OPEN = {"in_progress": "进行中", "blocked": "受阻", "paused": "已暂停"}
FIELD = re.compile(
    r"( *)(?:-|\*) (\*\*|)(目标|当前|支线|返回|下一步|假设|待定|暂存|阻塞|Goal|Current|Branch|Return|Next|"
    r"Assumption|Open|Later|Blocker)\2([:：])(.*\S.*)", re.IGNORECASE | re.ASCII)


def header_lines(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular file")
    with path.open("rb") as stream:
        prefix = stream.read(HEADER_BYTES + 1)
    if len(prefix) > HEADER_BYTES:
        # A cut-off value like "complete..." must not look like a valid status.
        prefix = prefix[:HEADER_BYTES].rpartition(b"\n")[0]
    return prefix.decode("utf-8-sig", errors="replace").splitlines()


def status(lines):
    # Reports can quote task records or show a template further down the page.
    state = None
    for line in lines:
        if not line.strip() or line.startswith("# "):
            continue
        if state and line.startswith("Updated UTC:"):
            continue
        match = HEADER.fullmatch(line.strip())
        if state:
            if re.match(r"(?:Status|状态)\s*[:：]", line.strip(), re.IGNORECASE | re.ASCII):
                return "unclassified"
            break
        if not match:
            return "unclassified"
        value = match[1].lower()
        state = ALIASES.get(value, value)
    return state or "unclassified"


def focus_lines(lines):
    # Only an opt-in first section. Never search the body for matching bullets.
    entries = []
    inside = False
    for line in lines:
        if not line.strip():
            if entries:
                break
            continue
        if inside:
            field = FIELD.fullmatch(line)
            if not field or not field[5].strip():
                break
            entries.append(f"{field[1]}- {field[3]}{field[4]}{field[5]}")
        elif line.rstrip() in ("## 主线", "## Focus"):
            inside = True
        elif not (line.startswith(("# ", "Updated UTC:")) or HEADER.fullmatch(line.strip())):
            break
    return entries


def check_directory():
    if DIRECTORY.parent.is_symlink() or DIRECTORY.is_symlink():
        raise ValueError("Task index skipped a symlinked .workstyle or tasks directory")


def check_record(name):
    check_directory()
    if Path(name).name != name or Path(name).suffix != ".md":
        raise ValueError("请指定 .workstyle/tasks 下的单个 Markdown 文件名")
    lines = header_lines(DIRECTORY / name)
    state = status(lines)
    if state == "unclassified":
        raise ValueError("无法识别 Status，请在标题后的第一行标明任务状态")
    if state in OPEN and not focus_lines(lines):
        raise ValueError("主线格式未识别，请在文件头 ## 主线 下使用连续的「- 当前：…」等条目")
    print("文件头可识别 · " + state)


def task_index(previews=None):
    check_directory()
    groups = {key: [] for key in (*OPEN, "complete", "superseded", "unclassified")}
    skipped = 0
    if DIRECTORY.exists():
        for path in DIRECTORY.iterdir():
            if path.suffix != ".md":
                continue
            try:
                lines = header_lines(path)
                state = status(lines)
                groups[state].append((path.stat().st_mtime_ns, path.name))
                if previews is not None and state in OPEN:
                    previews[path.name] = focus_lines(lines)
            except (OSError, ValueError):
                skipped += 1

    result = {"skipped": skipped}
    for key, matches in groups.items():
        names = [name for _, name in sorted(matches, reverse=True)]
        if key not in OPEN:
            result[key + "_count"] = len(names)
            result["recent_" + key] = names[:3]
        else:
            result[key] = names
    return result


def display(name, entries):
    for line in [name, *(entries or ["未识别主线格式，参见 workstyle-task 的 task-record.md"])]:
        print("".join(c if c.isprintable() else "?" for c in line))


def show_focus():
    previews = {}
    index = task_index(previews)
    goal = DIRECTORY.parent / "GOAL.md"
    print("项目主线 · 本地记录摘要，未核对实际进展")
    if goal.is_symlink() or goal.exists():
        try:
            display(str(goal), focus_lines(header_lines(goal)))
        except (OSError, ValueError):
            index["skipped"] += 1
    for state, label in OPEN.items():
        for name in index[state]:
            print()
            display(f"{label} · {name}", previews[name])
    if not previews:
        print("暂无标为进行中、受阻或暂停的任务。")
    print(f"已完成 {index['complete_count']} · 已取代 {index['superseded_count']} · "
          f"未分类 {index['unclassified_count']} · 跳过 {index['skipped']}")
    print("只显示文件头中的主线条目。需要结合原文梳理时用 llm-work focus。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--focus", action="store_true", help="display saved focus sections instead of a JSON index")
    mode.add_argument("--check", metavar="NAME", help="check one task header without printing its contents")
    args = parser.parse_args()
    try:
        if args.check is not None:
            check_record(args.check)
        elif args.focus:
            show_focus()
        else:
            print(json.dumps(task_index(), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
