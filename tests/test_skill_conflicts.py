"""Reinstall after an old Workstyle checkout has gone away."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import checkout


class SkillConflictTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root, self.env = checkout(self.base)
        self.home = self.base / "codex home"
        self.bindir = self.base / "bin"
        self.skills = self.home / "skills"
        self.skills.mkdir(parents=True)
        self.prototype = self.skills / "prototype"
        self.source = self.root / "workflow/upstream/prototype"
        self.old = self.base / "old checkout/workstyle/workflow/upstream/prototype"
        self.state = self.home / "workstyle-install.json"
        self.profile = self.home / "workstyle.config.toml"

    def invoke(self, *args, script="bootstrap.py", ok=True):
        result = subprocess.run([sys.executable, str(self.root / "workflow" / script),
                                 "--codex-home", str(self.home), "--bin-dir", str(self.bindir), *args],
                                env=self.env, cwd=self.base, capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_bootstrap_repairs_stale_links_without_state_and_restores_after_update(self):
        original = {"prototype": str(self.old), "retro": "../../llm-work-src/workflow/upstream/retro",
                    "workstyle-task": "../../llm-work/workflow/skills/workstyle-task"}
        for name, target in original.items():
            (self.skills / name).symlink_to(target)
        self.assertFalse(self.state.exists())
        result = self.invoke("--harness", "all")
        self.assertIn("Repaired", result.stdout)
        self.assertEqual(len(list(self.skills.iterdir())), 14)
        self.assertEqual(self.prototype.resolve(), self.source)
        for name in original:
            self.assertTrue((self.skills / name / "SKILL.md").is_file())
        backups = list((self.home / "backups").glob("*/skill-links.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text()), original)
        self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)
        self.invoke("--skip-deps", "--harness", "all")
        subprocess.run([str(self.bindir / "llm-work"), "update", "--no-pull", "--skip-deps"],
                       env=self.env, cwd=self.base, check=True, capture_output=True, text=True, timeout=25)
        self.assertEqual(list((self.home / "backups").glob("*/skill-links.json")), backups)
        self.invoke("--uninstall", script="install.py")
        for name, target in original.items():
            self.assertEqual(os.readlink(self.skills / name), target)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.profile.exists())

    def test_missing_skill_file_does_not_modify_old_target_directory(self):
        self.old.mkdir(parents=True)
        note = self.old / "notes.md"
        note.write_text("private")
        self.prototype.symlink_to(self.old)
        self.invoke("--workflow-only", "--skip-deps", "--update")
        self.assertEqual(self.prototype.resolve(), self.source)
        self.assertEqual(note.read_text(), "private")
        self.assertFalse((self.old / "SKILL.md").exists())
        self.invoke("--uninstall", script="install.py")
        self.assertEqual(os.readlink(self.prototype), str(self.old))

    def test_reports_all_unrelated_conflicts_before_npm_and_leaves_old_link(self):
        self.prototype.symlink_to(self.old)
        (self.skills / "retro").symlink_to("../custom/workflow/upstream/retro")
        (self.skills / "teach").symlink_to(self.old)  # Wrong skill name.
        (self.skills / "writing-for-agents").symlink_to("writing-for-agents")  # Cycle.
        personal = self.skills / "workstyle-task"
        personal.mkdir()
        (personal / "SKILL.md").write_bytes(b"original")
        result = self.invoke("--harness", "all", "--update", ok=False)
        self.assertNotIn("Running: npm ci", result.stdout)
        for name in ("retro", "teach", "writing-for-agents", "workstyle-task"):
            self.assertIn(str(self.skills / name), result.stderr)
        self.assertEqual((personal / "SKILL.md").read_bytes(), b"original")
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.state.exists())
        self.assertFalse(self.bindir.exists())
        self.assertFalse((self.home / "backups").exists())

    def test_live_skill_in_old_checkout_remains_protected(self):
        self.old.mkdir(parents=True)
        (self.old / "SKILL.md").write_text("custom skill")
        self.prototype.symlink_to(self.old)
        self.invoke("--update", script="install.py", ok=False)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual((self.prototype / "SKILL.md").read_text(), "custom skill")
        self.assertFalse(self.profile.exists())

    def test_never_replaces_a_command_or_foreign_profile(self):
        self.prototype.symlink_to(self.old)
        self.bindir.mkdir()
        command = self.bindir / "codex-work"
        command.symlink_to(self.base / "old checkout/workstyle/bin/codex-work")
        self.invoke("--skip-deps", ok=False)
        self.assertTrue(command.is_symlink())
        command.unlink()
        self.profile.write_bytes(b"own profile")
        self.invoke("--skip-deps", "--update", ok=False)
        self.assertEqual(self.profile.read_bytes(), b"own profile")
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertFalse((self.home / "backups").exists())

    def test_refuses_linked_backup_directory(self):
        self.prototype.symlink_to(self.old)
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.home / "backups").symlink_to(elsewhere)
        self.invoke("--skip-deps", ok=False)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertFalse(self.profile.exists())

    def test_failure_during_link_creation_restores_original_skill(self):
        self.prototype.symlink_to(self.old)
        self.bindir.write_bytes(b"blocker")
        self.invoke(script="install.py", ok=False)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual(list(self.skills.iterdir()), [self.prototype])
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.state.exists())

    def test_replaced_skill_is_never_overwritten_by_restore_or_another_repair(self):
        self.prototype.symlink_to(self.old)
        self.invoke(script="install.py")
        self.prototype.unlink()
        other = self.base / "llm-work/workflow/upstream/prototype"
        self.prototype.symlink_to(other)
        for action in ("--uninstall", "--update"):
            self.invoke(action, script="install.py", ok=False)
            self.assertEqual(os.readlink(self.prototype), str(other))
            self.assertTrue(self.state.is_file())
            self.assertTrue((self.skills / "workstyle-task").is_symlink())
            self.assertTrue((self.bindir / "codex-work").is_symlink())

    def test_uninstall_can_resume_after_one_link_was_already_restored(self):
        self.prototype.symlink_to(self.old)
        self.invoke(script="install.py")
        self.prototype.unlink()
        self.prototype.symlink_to(self.old)
        before = self.prototype.lstat().st_ino
        self.invoke("--uninstall", script="install.py")
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual(self.prototype.lstat().st_ino, before)
        self.assertFalse(os.path.lexists(self.bindir / "codex-work"))
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.state.exists())

    def test_failure_saving_state_rolls_back_new_profile_and_links(self):
        self.prototype.symlink_to(self.old)
        # Fail exactly at the last write, after the link and profile have changed.
        (self.root / "workflow/fail_state.py").write_text("""
import install
write = install.atomic_write
def fail_state(path, value):
    if path.name == "workstyle-install.json":
        raise OSError("simulated state write failure")
    write(path, value)
install.atomic_write = fail_state
try:
    install.main()
except OSError as error:
    raise SystemExit(str(error))
""")
        result = self.invoke(script="fail_state.py", ok=False)
        self.assertIn("simulated state write failure", result.stderr)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual(list(self.skills.iterdir()), [self.prototype])
        self.assertFalse(os.path.lexists(self.bindir / "codex-work"))
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.state.exists())
        self.invoke(script="install.py")
        self.assertEqual(self.prototype.resolve(), self.source)

    def test_repair_rejects_foreign_state_and_symlinked_skill_parent(self):
        self.prototype.symlink_to(self.old)
        self.state.write_text(json.dumps({"root": str(self.base / "elsewhere")}))
        self.invoke("--update", script="install.py", ok=False)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.state.unlink()
        external = self.base / "external"
        self.skills.rename(external)
        self.skills.symlink_to(external)
        self.invoke("--skip-deps", ok=False)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertFalse(self.profile.exists())

    def test_update_preview_is_read_only_and_refuses_a_later_conflict(self):
        self.invoke("--skip-deps", "--workflow-only")
        self.prototype.unlink()
        self.prototype.symlink_to(self.old)
        command = [str(self.bindir / "llm-work"), "update", "--no-pull", "--dry-run"]
        previous = self.state.read_bytes()
        subprocess.run(command, cwd=self.base, env=self.env, capture_output=True, check=True, timeout=20)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual(self.state.read_bytes(), previous)
        self.assertFalse((self.home / "backups").exists())
        self.old.mkdir(parents=True)
        (self.old / "SKILL.md").write_text("live")
        result = subprocess.run(command, cwd=self.base, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.prototype), result.stderr)
        self.assertEqual(os.readlink(self.prototype), str(self.old))
        self.assertEqual(self.state.read_bytes(), previous)
