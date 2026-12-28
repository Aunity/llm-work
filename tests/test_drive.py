"""Use the installed launcher and deterministic local stand-ins, never accounts."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from support import checkout

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if "--help" in sys.argv:
    print("Cursor Agent --print --workspace --plugin-dir --append-system-prompt --resume --continue")
    sys.exit()
with Path(os.environ["CAPTURE"]).open("a") as h:
    h.write(json.dumps(sys.argv[1:]) + "\n")
seq = json.loads(os.environ.get("STEPS", "[]"))
if not seq and os.environ.get("WAIT_FOR_SIGNAL"):
    import signal, time
    os.closerange(3, 256)  # Real Codex drops inherited descriptors on startup.
    signal.signal(signal.SIGINT, lambda *args: sys.exit(17))
    Path("waiting").touch()
    time.sleep(20)
if not seq:
    print("interactive")
    sys.exit()
i = len(Path(os.environ["CAPTURE"]).read_text().splitlines())
state = seq[i-1]
if state == 'error':
    sys.exit(19)
if state == 'readonly':
    print('WORKSTYLE_READ_ONLY_DONE')
    sys.exit()
if state == 'false-done':
    print('WORKSTYLE_DONE')
    sys.exit()
if state in ("slow", "ignore"):
    import signal, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN if state == "ignore" else lambda *args: sys.exit(0))
    Path("waiting").touch()
    time.sleep(20)
if state not in ("none", "empty", "unchanged", "blocked-output", "paused-output"):
    record = Path(".workstyle/tasks") / ("other.md" if state == "switch" else "run.md")
    record.parent.mkdir(parents=True, exist_ok=True)
    header = state if state in ("complete","paused","blocked","superseded") else "in_progress"
    if state == "conflict": header += "\n状态：paused"
    goal = "unrelated" if state == "drift" else "PRIVATE"
    cur = "first" if state == "same" else state
    tail = "" if state == "no-next" else "- 下一步：verify"
    record.write_text(f"# title\nStatus: {header}\nUpdated UTC: {i}\n## 主线\n- 目标：{goal}\n- 当前：{cur}\n{tail}\n")
print("message")
if state == "complete": print("WORKSTYLE_DONE")
elif state == "premature": print("WORKSTYLE_DONE")
elif state == "mixed": print("WORKSTYLE_BLOCKED\nWORKSTYLE_NEXT")
elif state == "blocked-output": print("WORKSTYLE_BLOCKED")
elif state == "paused-output": print("WORKSTYLE_PAUSED")
elif state == "empty": print("ignored WORKSTYLE_NEXT")
else: print("WORKSTYLE_NEXT")
'''


class DriveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root, self.env = checkout(self.base)
        self.project = self.base / "项目 with spaces"
        self.project.mkdir()
        self.cap = self.base / "calls"
        codex = self.base / "codex"
        codex.mkdir()
        (codex / "workstyle.config.toml").write_text("# test")
        self.env.update(CODEX_HOME=str(codex), CAPTURE=str(self.cap))
        for h in ("codex", "claude", "cursor-agent"):
            (self.base / "runtime" / h).write_text(FAKE)

    def launch(self, *args, check=True, steps=()):
        return subprocess.run([sys.executable, str(self.root / "bin/llm-work"), *args],
                              cwd=self.project, text=True, capture_output=True, timeout=8, check=check,
                              env={**self.env, "STEPS": json.dumps(steps)})

    def install(self, harness):
        subprocess.run([sys.executable, str(self.root / "workflow/adapter_install.py"),
                        "--harness", harness, "--bin-dir", str(self.base / "bin")],
                       env=self.env, capture_output=True, text=True, check=True)

    def calls(self):
        return [json.loads(row) for row in self.cap.read_text().splitlines()]

    def test_drive_request_literal_and_no_task_data_in_argv(self):
        tasks = self.project / ".workstyle/tasks"
        tasks.mkdir(parents=True)
        (tasks / "private-filename.md").write_text("Status: paused\n## 主线\n- 目标：PRIVATE")
        for h in ("codex", "claude", "cursor"):
            if h != "codex":
                self.install(h)
            for req in ([], ["--request", "只读 $(touch evil)\n$HOME"]):
                result = self.launch("drive", "--harness", h, *req)
                self.assertEqual(result.stdout.strip(), "interactive")
                argv = self.calls()[-1]
                p = argv[-1]
                self.assertNotIn("PRIVATE", p)
                self.assertNotIn("private-filename", p)
                self.assertNotIn("evil", os.listdir(self.project))
                self.assertIn("workstyle-task", p)
                self.assertIn("read-only", p)
                self.assertIn("paused", p)
                self.assertIn("milestone", p)
                self.assertIn("one unambiguous", p)
                if req:
                    self.assertTrue(p.endswith(req[-1]))
                if h == "codex":
                    self.assertIn("create_goal", p)
                    self.assertIn("--profile", argv)
                    self.assertFalse(p.startswith("/goal"))
                else:
                    self.assertTrue(p.startswith("/goal "))
                    self.assertIn("--plugin-dir", argv)
                if h == "cursor":
                    self.assertIn("Workstyle session instructions", p)
                self.assertTrue(set(argv).isdisjoint({"--trust","--force","--approve-mcps",
                                                       "--dangerously-skip-permissions","--skip-git-repo-check"}))

    def test_no_cli_no_writes_for_local_status_and_busy_lock(self):
        fd = os.open(self.project, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.assertIn("占用", self.launch("drive", "--status").stdout)
            run = self.launch("drive", check=False)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("drive", run.stderr)
            self.assertFalse(self.cap.exists())
        finally:
            os.close(fd)
        self.env["PATH"] = ""
        self.assertIn("空闲", self.launch("drive", "--status").stdout)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_invalid_options_and_dry_run(self):
        for args in (("drive","--rounds","0","--request","test"), ("continue","--rounds","2"),
                     ("drive","--rounds","2"), ("drive","--status","--request","task"),
                     ("drive","--request"," "), ("drive","--status","--rounds","2"),
                     ("drive","--mcp"), ("work","--status")):
            self.assertEqual(self.launch(*args, check=False).returncode, 2)
        out = self.launch("drive","--rounds","2","--request","inspect","--dry-run")
        self.assertEqual(json.loads(out.stdout)["rounds"], 2)
        self.assertFalse(self.cap.exists())
        self.assertEqual(list(self.project.iterdir()), [])

    def batch(self, steps, n=5, h="codex"):
        if self.cap.exists():
            self.cap.unlink()
        return self.launch("drive","--rounds",str(n),"--harness",h,"--request","verify this",
                           steps=steps, check=False)

    def test_rounds_require_actual_progress_and_keep_goal_across_clis(self):
        for h in ("codex","claude","cursor"):
            if h != "codex":
                self.install(h)
            out = self.batch(["first","second","complete"], h=h)
            self.assertEqual(out.returncode, 0, out.stderr)
            calls = self.calls()
            self.assertEqual(len(calls), 3)
            for argv in calls:
                self.assertIn("exec" if h=="codex" else "--print", argv)
                self.assertNotIn("PRIVATE", str(argv))
                self.assertNotIn("run.md", str(argv))
                self.assertNotIn("--skip-git-repo-check", argv)
                self.assertFalse(argv[-1].startswith("/goal"))
                self.assertIn("verify this", argv[-1])
                self.assertIn("WORKSTYLE_NEXT", argv[-1])
            self.assertNotIn("PRIVATE", out.stderr)
            self.assertIn("rounds=3", out.stderr)
            (self.project / ".workstyle/tasks/run.md").unlink()

    def test_no_retry_of_failures_no_progress_or_unapproved_switch(self):
        for step in ("unchanged", "same", "no-next", "drift", "paused", "blocked", "superseded", "switch",
                     "empty", "error", "premature", "mixed", "blocked-output", "paused-output", "readonly", "conflict"):
            with self.subTest(step=step):
                out = self.batch(["first",step,"complete"])
                self.assertEqual(out.returncode, 19 if step=="error" else 3, out.stderr)
                self.assertEqual(len(self.calls()),2)
                for file in (self.project / ".workstyle/tasks").iterdir():
                    file.unlink()
        out = self.batch(["none","complete"])
        self.assertEqual(out.returncode, 3)
        self.assertEqual(len(self.calls()),1)
        self.assertEqual(self.batch(["a","b","a","complete"]).returncode,3)
        self.assertEqual(len(self.calls()),3)
        self.assertEqual(self.batch(["new","complete"],1).returncode,3)
        self.assertEqual(len(self.calls()),1)

    def test_linked_state_refused_before_batch(self):
        (self.project / ".workstyle").symlink_to(self.base, target_is_directory=True)
        self.assertNotEqual(self.batch(["first"]).returncode,0)
        self.assertFalse(self.cap.exists())

    def test_read_only_single_call_and_native_limit(self):
        self.assertEqual(self.batch(["readonly"]).returncode, 0)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(list(self.project.iterdir()), [])
        self.install("claude")
        for long in ("x" * 4000, "🚀" * 1800):
            result = self.launch("drive", "--harness", "claude", "--request", long, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(long, result.stderr)
        self.assertEqual(len(self.calls()), 1)

    def test_unchanged_record_cannot_confirm_completion(self):
        record = self.project / ".workstyle/tasks/run.md"
        record.parent.mkdir(parents=True)
        for status in ("in_progress", "paused", "blocked"):
            record.write_text(f"Status: {status}\n")
            self.assertEqual(self.batch(["false-done"]).returncode, 3)
            self.assertEqual(len(self.calls()), 1)
            self.assertEqual(self.batch(["readonly"]).returncode, 0)

    def test_explicit_first_round_resumption_still_needs_progress(self):
        record = self.project / ".workstyle/tasks/run.md"
        record.parent.mkdir(parents=True)
        for state, request in (("paused", "恢复已暂停的核对"), ("blocked", "已补新输入，继续核对")):
            record.write_text(f"Status: {state}\n## Focus\n- Goal: PRIVATE\n- Current: old\n- Next: validate")
            if self.cap.exists():
                self.cap.unlink()
            self.launch("drive", "--rounds", "2", "--request", request, steps=["first", "complete"])
            self.assertEqual(len(self.calls()), 2)

    def interrupt(self, state):
        run = [sys.executable, str(self.root / "bin/llm-work"), "drive"]
        if state:
            run += ["--rounds", "3", "--request", "wait"]
        env = {**self.env, "STEPS": json.dumps([state, "complete"] if state else []), "WAIT_FOR_SIGNAL": "1"}
        with subprocess.Popen(run, cwd=self.project, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env) as child:
            try:
                for _ in range(100):
                    if (self.project / "waiting").exists():
                        break
                    time.sleep(0.03)
                self.assertTrue((self.project / "waiting").exists())
                self.assertIn("占用", self.launch("drive", "--status").stdout)
            finally:
                child.send_signal(signal.SIGTERM if state else signal.SIGINT)
                child.communicate(timeout=7)
        self.assertEqual(child.returncode, 128 + signal.SIGTERM if state else 17)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("空闲", self.launch("drive", "--status").stdout)

    def test_sigterm_halts_batch_even_on_clean_child_exit(self):
        self.interrupt("slow")

    def test_unresponsive_batch_is_terminated(self):
        self.interrupt("ignore")

    def test_interactive_keeps_lock_and_receives_sigint(self):
        self.interrupt(None)
