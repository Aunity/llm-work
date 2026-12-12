"""Read task headers in the current project. Only --focus prints saved focus notes."""
import argparse
import json
from pathlib import Path
import re
import sys

DIRECTORY = Path(".workstyle/tasks")
HEADER = re.compile(r"(?:Status|状态)\s*[:：]\s*(in_progress|blocked|paused|complete|superseded)",
                    re.IGNORECASE | re.ASCII)
HEADER_BYTES = 2048
OPEN = {"in_progress": "进行中", "blocked": "受阻", "paused": "已暂停"}
FIELD = re.compile(
    r" *- (?:目标|当前|支线|返回|下一步|假设|待定|暂存|阻塞|Goal|Current|Branch|Return|Next|"
    r"Assumption|Open|Later|Blocker)[:：].+", re.IGNORECASE | re.ASCII)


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
    for line in lines:
        if not line.strip() or line.startswith("# "):
            continue
        match = HEADER.fullmatch(line.strip())
        return match[1].lower() if match else "unclassified"
    return "unclassified"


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
            if not FIELD.fullmatch(line):
                break
            entries.append(line)
        elif line.rstrip() in ("## 主线", "## Focus"):
            inside = True
        elif not (line.startswith(("# ", "Updated UTC:")) or HEADER.fullmatch(line.strip())):
            break
    return entries


def task_index(previews=None):
    if DIRECTORY.parent.is_symlink() or DIRECTORY.is_symlink():
        raise ValueError("Task index skipped a symlinked .workstyle or tasks directory")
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
    for line in [name, *entries]:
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
    parser.add_argument("--focus", action="store_true", help="display saved focus sections instead of a JSON index")
    args = parser.parse_args()
    try:
        if args.focus:
            show_focus()
        else:
            print(json.dumps(task_index(), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
