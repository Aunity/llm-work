"""The optional task index reads metadata in the selected working directory only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "workflow/skills/workstyle-task/scripts/task_index.py"


class TaskIndexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "项目 with spaces"
        self.project.mkdir()
        self.tasks = self.project / ".workstyle/tasks"

    def run_index(self, check=True):
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT)], cwd=self.project,
                              capture_output=True, text=True, check=check, timeout=5)

    def test_missing_directory_does_not_create_state(self):
        self.assertEqual(json.loads(self.run_index().stdout)["in_progress"], [])
        self.assertEqual(list(self.project.iterdir()), [])

    def test_mixed_records_remain_distinct_and_bodies_are_private(self):
        self.tasks.mkdir(parents=True)
        records = {"one.md": "Status: in_progress", "two.md": "状态：in_progress",
                   "wait.md": "Status: blocked", "later.md": "Status: paused",
                   "old.md": "Status: complete", "unknown.md": "Status: custom"}
        for name, header in records.items():
            (self.tasks / name).write_text(f"# PRIVATE TITLE\n\n{header}\n\nPRIVATE BODY\nStatus: complete\n")
        (self.tasks / "report.md").write_text("# Report\n\n```markdown\nStatus: in_progress\n```")
        (self.tasks / "stats.json").write_text("Status: in_progress")
        (self.tasks / "nested").mkdir()
        (self.tasks / "nested/other.md").write_text("Status: in_progress")
        before = {p: p.stat().st_mtime_ns for p in self.project.rglob("*")}
        out = self.run_index().stdout
        self.assertNotIn("PRIVATE", out)
        index = json.loads(out)
        self.assertCountEqual(index["in_progress"], ["one.md", "two.md"])
        self.assertEqual(index["blocked"], ["wait.md"])
        self.assertEqual(index["paused"], ["later.md"])
        self.assertEqual(index["recent_complete"], ["old.md"])
        self.assertEqual(index["unclassified_count"], 2)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.project.rglob("*")})

    def test_complete_history_is_bounded_without_hiding_active_work(self):
        self.tasks.mkdir(parents=True)
        (self.tasks / "earlier.md").write_text("Status: in_progress\n")
        for n in range(10):
            record = self.tasks / f"task-{n}.md"
            record.write_text("Status: complete\n")
            os.utime(record, (100 - n, 100 - n))
        index = json.loads(self.run_index().stdout)
        self.assertEqual(index["in_progress"], ["earlier.md"])
        self.assertEqual(index["complete_count"], 10)
        self.assertEqual(index["recent_complete"], ["task-0.md", "task-1.md", "task-2.md"])

    def test_incomplete_header_cannot_mark_work_complete(self):
        self.tasks.mkdir(parents=True)
        end = b"\nStatus: complete"
        (self.tasks / "cut.md").write_bytes(b"# " + b"x" * (2046 - len(end)) + end + b"ly unknown\n")
        (self.tasks / "done.md").write_text("\ufeff# 主题\r\n状态：complete", encoding="utf-8")
        index = json.loads(self.run_index().stdout)
        self.assertEqual(index["recent_unclassified"], ["cut.md"])
        self.assertEqual(index["recent_complete"], ["done.md"])

    def test_links_never_supply_records(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text("Status: in_progress\n")
        self.tasks.parent.mkdir()
        self.tasks.symlink_to(outside, target_is_directory=True)
        run = self.run_index(check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("symlinked", run.stderr)
        self.assertNotIn("secret", run.stdout + run.stderr)
        self.tasks.unlink()
        self.tasks.mkdir()
        (self.tasks / "link.md").symlink_to(outside / "secret.md")
        index = json.loads(self.run_index().stdout)
        self.assertEqual(index["in_progress"], [])
        self.assertEqual(index["skipped"], 1)

    def test_symlinked_workstyle_directory_is_refused(self):
        (self.root / "tasks").mkdir()
        self.tasks.parent.symlink_to(self.root, target_is_directory=True)
        run = self.run_index(check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("symlinked", run.stderr)
