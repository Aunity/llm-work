"""Local focus is an explicit view of saved notes. No model or installation required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LocalFocusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.project = self.base / "样例 project"
        self.project.mkdir()
        self.state = self.project / ".workstyle"
        self.tasks = self.state / "tasks"
        self.home = self.base / "unused home"
        self.home.mkdir()
        (self.home / "settings.json").write_text("invalid and irrelevant")

    def launch(self, *args, check=True, legacy=False):
        env = dict(PATH="", HOME=str(self.base), WORKSTYLE_HOME=str(self.home), LANG="C.UTF-8")
        binary = "codex-work" if legacy else "llm-work"
        return subprocess.run([sys.executable, str(ROOT / "bin" / binary), *args],
                              cwd=self.project, env=env, text=True, capture_output=True, timeout=5, check=check)

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.project.rglob("*")}

    def test_header_aliases_and_validation_are_private(self):
        self.tasks.mkdir(parents=True)
        (self.tasks / "a.md").write_text("Status: completed\n## 主线\n- 当前：PRIVATE")
        record = self.tasks / "b.md"
        record.write_text("Status: in-progress\n## 主线\n* **当前**：核查\n* 下一步：比对\n")
        out = self.launch("focus", "--local").stdout
        for part in ("已完成 1", "核查", "比对"):
            self.assertIn(part, out)
        self.assertNotIn("PRIVATE", out)
        self.launch("focus", "--local", "--check", "b.md")
        record.write_text("Status: in_progress\n## 主线\n- 12 月：PRIVATE\n- 当前：PRIVATE")
        before = self.snapshot()
        out = self.launch("focus", "--local").stdout
        self.assertIn("格式", out)
        self.assertNotIn("PRIVATE", out)
        for name in ("b.md", "../b.md", str(record), "missing.md"):
            bad = self.launch("focus", "--local", "--check", name, check=False)
            self.assertNotEqual(bad.returncode, 0)
            self.assertNotIn("PRIVATE", bad.stderr + bad.stdout)
        self.assertEqual(before, self.snapshot())

    def test_empty_without_cli_or_settings(self):
        for legacy in (False, True):
            output = self.launch("focus", "--local", legacy=legacy).stdout
            self.assertIn("暂无", output)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_local_never_resolves_an_invalid_workstyle_home(self):
        self.home = Path("~___missing_workstyle_user___/data")
        self.assertIn("暂无", self.launch("focus", "--local").stdout)
        self.assertEqual(json.loads(self.launch("focus", "--local", "--dry-run").stdout)["harness"], "local")

    def test_standalone_project_goal_needs_no_task_directory(self):
        self.state.mkdir()
        (self.state / "GOAL.md").write_text("# Current\n\n## Focus\n- Goal: hand off the new spec\n"
                                           "- Open: owner approval\n\n## History\n- Goal: private old spec")
        before = self.snapshot()
        out = self.launch("focus", "--local").stdout
        self.assertIn("hand off the new spec", out)
        self.assertIn("owner approval", out)
        self.assertNotIn("private old spec", out)
        self.assertEqual(before, self.snapshot())

    def test_nested_branches_are_scoped_and_local_only(self):
        other = self.base / "另一项目"
        tasks = other / ".workstyle/tasks"
        tasks.mkdir(parents=True)
        goal = tasks.parent / "GOAL.md"
        goal.write_text("# 项目 PRIVATE\n\n## 主线\n\n- 目标：交付报告\n- 待定：追加复查\n\n## 历史\n- 目标：PRIVATE")
        active = tasks / "report.md"
        active.write_text("# PRIVATE\n\nStatus: in_progress\nUpdated UTC: 2026-12-01 00:00\n\n"
                          "## 主线\n\n- 当前：核对异常值\n- 返回：更新主表\n"
                          "  - 返回：比较两组参数\n- 下一步：查看原始输出\n- 暂存：图例配色\n"
                          "\n## 证据\n- 目标：PRIVATE\n")
        (tasks / "prior.md").write_text("Status: complete\n\n## 主线\n- 目标：PRIVATE\n")
        (self.project / "README.md").write_text("PRIVATE")
        before = {p: p.stat().st_mtime_ns for p in other.rglob("*")}
        flags = ("focus", "--local", "-C", str(other))
        out = self.launch(*flags).stdout
        for value in ("GOAL.md", "交付报告", "追加复查", "report.md", "核对异常值", "更新主表",
                      "比较两组参数", "查看原始输出", "图例配色"):
            self.assertIn(value, out)
        self.assertLess(out.index("更新主表"), out.index("比较两组参数"))
        self.assertNotIn("PRIVATE", out)
        self.assertNotIn("prior.md", out)
        dry = json.loads(self.launch(*flags, "--dry-run").stdout)
        self.assertEqual(dry["cwd"], str(other))
        self.assertNotIn("核对异常值", str(dry))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in other.rglob("*")})
        self.assertIn("暂无", self.launch("focus", "--local").stdout)

    def test_statuses_and_legacy_records_do_not_select_a_winner(self):
        self.tasks.mkdir(parents=True)
        for status in ("paused", "blocked", "in_progress"):
            (self.tasks / (status + ".md")).write_text(
                f"Status: {status}\n\n## Focus\n- Next: verify {status}\n")
        (self.tasks / "legacy.md").write_text("Status: in_progress\n\n## Other\nPRIVATE\n## Focus\n- Next: PRIVATE")
        (self.tasks / "report.md").write_text("# PRIVATE\n## Focus\n- Next: PRIVATE")
        before = self.snapshot()
        out = self.launch("focus", "--local").stdout
        for name in ("legacy.md", "verify paused", "verify blocked", "verify in_progress",
                     "进行中", "暂停", "受阻", "未分类"):
            self.assertIn(name, out)
        self.assertNotIn("PRIVATE", out)
        self.assertEqual(before, self.snapshot())

    def test_superseded_is_neither_active_nor_a_delivered_result(self):
        self.tasks.mkdir(parents=True)
        (self.tasks / "old.md").write_text("Status: superseded\n\n## Focus\n- Next: OBSOLETE")
        (self.tasks / "other.md").write_text("Status: complete\n")
        out = self.launch("focus", "--local").stdout
        self.assertIn("已取代 1", out)
        self.assertIn("已完成 1", out)
        self.assertIn("未分类 0", out)
        self.assertNotIn("OBSOLETE", out)
        self.assertNotIn("old.md", out)

    def test_unicode_lookalikes_do_not_block_other_records(self):
        self.tasks.mkdir(parents=True)
        for state in ("İN_PROGRESS", "pauſed", "IN_PROGRESS"):
            (self.tasks / (state + ".md")).write_text(f"状态：{state}\n")
        out = self.launch("focus", "--local").stdout
        self.assertIn("进行中 · IN_PROGRESS.md", out)
        self.assertIn("未分类 2", out)

    def test_published_example_is_displayable_and_index_remains_metadata_only(self):
        skill = ROOT / "workflow/skills/workstyle-task"
        template = (skill / "references/task-record.md").read_text().split("```markdown\n")[1].split("```")[0]
        self.tasks.mkdir(parents=True)
        (self.tasks / "example.md").write_text(template)
        out = self.launch("focus", "--local").stdout
        rows = [s for s in template.splitlines() if s.lstrip().startswith("- ")]
        self.assertGreaterEqual(len(rows), 5)
        self.assertIn("\n".join(rows), out)
        self.assertNotIn("Acceptance and evidence", out)
        data = subprocess.check_output([sys.executable, "-I", "-B", str(skill / "scripts/task_index.py")],
                                       cwd=self.project, text=True)
        self.assertEqual(json.loads(data)["in_progress"], ["example.md"])
        self.assertNotIn("主线", data)
        self.assertNotIn("复算", data)

    def test_skip_links_and_special_files_and_refuse_linked_directories(self):
        outside = self.base / "private.md"
        outside.write_text("Status: in_progress\n## 主线\n- 目标：PRIVATE")
        self.tasks.mkdir(parents=True)
        (self.state / "GOAL.md").symlink_to(outside)
        (self.tasks / "link.md").symlink_to(outside)
        os.mkfifo(self.tasks / "pipe.md")
        out = self.launch("focus", "--local").stdout
        self.assertIn("跳过", out)
        self.assertNotIn("PRIVATE", out)
        self.state.rename(self.base / "saved")
        self.state.symlink_to(self.base / "saved", target_is_directory=True)
        run = self.launch("focus", "--local", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("symlinked", run.stderr)
        self.assertNotIn("PRIVATE", run.stdout + run.stderr)

    def test_preview_filters_terminal_controls_and_stops_at_other_content(self):
        self.tasks.mkdir(parents=True)
        record = self.tasks / "file\nname.md"
        record.write_text("Status: in_progress\n## 主线\n- 目标：one\x1b[2J\u202etwo\n"
                          "- 凭据：PRIVATE\n\n## 证据\n- 目标：PRIVATE\n")
        out = self.launch("focus", "--local").stdout
        self.assertIn("one", out)
        for forbidden in ("\x1b", "\u202e", "file\nname", "PRIVATE"):
            self.assertNotIn(forbidden, out)

    def test_incompatible_flags_are_rejected(self):
        for args in (("continue",), ("focus", "--request", "task"), ("focus", "--harness", "claude"),
                     ("focus", "--last"), ("focus", "--mcp"), ("use", "codex")):
            run = self.launch(*args, "--local", check=False)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertIn(next((a for a in args if a in ("--last", "--mcp")), "--local"), run.stderr)
        self.assertEqual(list(self.project.iterdir()), [])
