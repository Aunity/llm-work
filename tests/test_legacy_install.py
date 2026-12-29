"""Migrate a pre-registration Workstyle installation without reading a real Codex home."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import checkout


class LegacyInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root, self.env = checkout(base)
        self.home = base / "user/.codex"
        self.home.mkdir(parents=True)
        self.env["CODEX_HOME"] = str(self.home)
        self.bindir = base / "user/.local/bin"
        self.profile = self.home / "workstyle.config.toml"
        self.state = self.home / "workstyle-install.json"
        self.config = self.home / "config.toml"
        self.agents = self.home / "AGENTS.md"
        self.baseline = self.home / "baseline-install.json"
        self.skills = self.home / "skills"
        self.backups = self.home / "backups"
        self.old = base / "previous checkout/workstyle"
        shutil.copytree(self.root, self.old)
        self.config.write_bytes(b'model = "personal"\n[mcp_servers.other]\ncommand = "keep-me"\n')
        self.run_script("workflow/install.py", "--bin-dir", base / "previous bin", root=self.old)
        self.run_script("baseline/apply.py", root=self.old)
        self.state.unlink()
        self.registered = self.baseline.read_bytes()
        self.baseline.unlink()
        self.old.rename(base / "retired")
        self.original_links = {link: os.readlink(link) for link in self.skills.iterdir()}
        self.prior_backups = set(self.backups.iterdir())

    def run_script(self, script, *args, root=None, ok=True):
        result = subprocess.run([sys.executable, str((root or self.root) / script), *map(str, args)],
                                cwd=self.home.parent, env=self.env, capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def bootstrap(self, *args, ok=True):
        return self.run_script("workflow/bootstrap.py", "--bin-dir", self.bindir, "--skip-deps", *args, ok=ok)

    def uninstall(self, ok=True):
        return self.run_script("workflow/install.py", "--uninstall", "--bin-dir", self.bindir, ok=ok)

    def test_full_migration_preserves_preferences_and_restores_all_originals(self):
        # The first profile template used a multiline string for the rules.
        core = (self.root / "workflow/core.md").read_text()
        original = self.profile.read_text().replace(json.dumps(core), '"""\n' + core + '"""')
        original = original.replace('"xhigh"', '"high" # preference\nmodel = "private-model"', 1)
        original += '\n[tui]\nsidebar_width_percent = 42\n[projects."/sample"]\ntrust_level = "trusted"\n'
        self.profile.write_bytes(original.replace("\n", "\r\n").encode())
        old_rules = self.agents.read_text().replace("当前工具实际可用", "当前 Codex 实际可用")
        self.agents.write_text(old_rules)
        originals = {p: p.read_bytes() for p in (self.profile, self.config, self.agents)}
        result = self.bootstrap("--harness", "all")
        self.assertIn("Migrating verified", result.stdout)
        for path in (self.config, self.profile):
            self.assertIn(str(self.root), path.read_text())
            self.assertNotIn(str(self.old), path.read_text())
        self.assertIn(b'command = "keep-me"', self.config.read_bytes())
        self.assertIn(b'"high" # preference\r\nmodel = "private-model"', self.profile.read_bytes())
        self.assertIn(b'trust_level = "trusted"', self.profile.read_bytes())
        self.assertNotIn("private-model", self.state.read_text())
        self.assertEqual(len(self.original_links), 14)
        self.assertTrue(all((p / "SKILL.md").is_file() for p in self.original_links))
        backups = set(self.backups.iterdir()) - self.prior_backups
        self.assertEqual(len(backups), 2)
        baseline = next(p for p in backups if (p / "manifest.json").is_file())
        for path, data in originals.items():
            saved = next(p / path.name for p in backups if (p / path.name).is_file())
            self.assertEqual(saved.read_bytes(), data)
        self.bootstrap("--harness", "all")
        self.bootstrap("--update")
        self.assertEqual(set(self.backups.iterdir()) - self.prior_backups, backups)
        self.run_script("baseline/apply.py", "--restore", baseline)
        self.uninstall()
        for path, data in originals.items():
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual({p: os.readlink(p) for p in self.skills.iterdir()}, self.original_links)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.baseline.exists())

    def test_workflow_only_never_touches_baseline_and_handles_later_full_install(self):
        original = self.config.read_bytes()
        self.bootstrap("--workflow-only")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(self.baseline.exists())
        self.assertEqual(os.readlink(self.skills / "rdkit"), self.original_links[self.skills / "rdkit"])
        self.bootstrap()
        self.assertTrue((self.skills / "rdkit/SKILL.md").is_file())
        self.assertIn(str(self.root), self.config.read_text())

    def test_missing_state_never_authorizes_personal_or_modified_profile(self):
        original = self.profile.read_bytes()
        node = json.dumps(shutil.which("node", path=self.env["PATH"])).encode()
        for edited in (original.replace(node, b'"/opt/private-wrapper"'),
                       original.replace(b'"on-request"', b'"never"'),
                       original.replace(b'--isolated', b'--custom-flag'),
                       original.replace(b'"workspace-write"', b'"danger-full-access"'),
                       original.replace(b'Source: ', b'Source: /unrelated'),
                       original.replace(b'Workstyle is', b'User instruction is'),
                       original.replace(b'required = false', b'required = 0', 1),
                       original + b'\n[mcp_servers.other]\ncommand = "custom"\n',
                       b'# my personal configuration\n', b'broken = ['):
            self.assertNotEqual(edited, original)
            self.profile.write_bytes(edited)
            for flags in ((), ("--update",)):
                self.run_script("workflow/install.py", "--bin-dir", self.bindir, *flags, ok=False)
                self.assertEqual(self.profile.read_bytes(), edited)
                self.assertFalse(self.state.exists())
                self.assertEqual(set(self.backups.iterdir()), self.prior_backups)
                self.assertEqual(os.readlink(self.skills / "prototype"), self.original_links[self.skills / "prototype"])

    def test_conflicting_baseline_retains_originals_and_retries(self):
        original = self.config.read_bytes()
        edited = original.replace(b"--isolated", b"--custom-flag")
        self.config.write_bytes(edited)
        result = self.bootstrap(ok=False)
        self.assertIn("Existing MCP definition", result.stderr)
        self.assertEqual(self.config.read_bytes(), edited)
        self.assertFalse(self.baseline.exists())
        self.assertEqual(os.readlink(self.skills / "rdkit"), self.original_links[self.skills / "rdkit"])
        self.config.write_bytes(original)
        self.bootstrap()
        self.assertTrue((self.skills / "rdkit/SKILL.md").is_file())

    def test_profile_and_backup_are_protected_on_uninstall(self):
        self.bootstrap("--workflow-only", "--update")
        installed = self.profile.read_bytes()
        self.profile.write_bytes(installed + b"# local change\n")
        self.uninstall(ok=False)
        self.assertEqual(self.profile.read_bytes(), installed + b"# local change\n")
        self.profile.write_bytes(installed)
        backup = next(self.backups.glob("workstyle-*/workstyle.config.toml"))
        backup.write_bytes(b"broken")
        self.uninstall(ok=False)
        self.assertTrue(self.state.is_file())
        self.assertEqual(self.profile.read_bytes(), installed)
        self.assertTrue((self.skills / "prototype/SKILL.md").is_file())

    def test_registered_baseline_without_workflow_state_has_lossless_rollback(self):
        self.baseline.write_bytes(self.registered)
        original = self.config.read_bytes()
        self.bootstrap()
        self.assertTrue((self.skills / "rdkit/SKILL.md").is_file())
        backup = next(p for p in set(self.backups.iterdir()) - self.prior_backups if (p / "manifest.json").is_file())
        self.run_script("baseline/apply.py", "--restore", backup)
        self.uninstall()
        self.assertEqual(self.baseline.read_bytes(), self.registered)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual({p: os.readlink(p) for p in self.skills.iterdir()}, self.original_links)

    def test_baseline_write_failure_restores_links_for_retry(self):
        script = self.root / "baseline/apply.py"
        source = script.read_text()
        script.write_text(source.replace('    atomic_write(agents, desired_agents, 0o644)',
                                        '    raise OSError("simulated AGENTS failure")'))
        result = self.bootstrap(ok=False)
        self.assertIn("simulated AGENTS failure", result.stderr)
        self.assertFalse(self.baseline.exists())
        for link, target in self.original_links.items():
            if "/baseline/skills/" in target:
                self.assertEqual(os.readlink(link), target)
        script.write_text(source)
        self.bootstrap()
        self.assertTrue((self.skills / "rdkit/SKILL.md").is_file())

    def test_older_playwright_revision_and_prepended_model_are_supported(self):
        old = self.profile.read_bytes()
        chrome = str(self.root.parent / "runtime/chromium").encode()
        previous = old.replace(chrome, b"/cache/chromium-1234/chrome-linux64/chrome")
        self.assertNotEqual(old, previous)
        self.profile.write_bytes(b'model = "personal"\n' + previous)
        self.bootstrap("--workflow-only")
        self.assertTrue(self.profile.read_bytes().startswith(b'model = "personal"\n'))
        self.assertIn(chrome, self.profile.read_bytes())

    def test_custom_browser_requires_the_same_explicit_choice(self):
        chrome = self.root.parent / "runtime/chromium"
        custom = self.root.parent / "private browser"
        shutil.copy2(chrome, custom)
        previous = self.profile.read_bytes().replace(bytes(chrome), bytes(custom))
        self.profile.write_bytes(previous)
        self.bootstrap("--workflow-only", ok=False)
        self.assertEqual(self.profile.read_bytes(), previous)
        self.bootstrap("--workflow-only", "--browser-executable", custom)
        self.assertIn(bytes(custom), self.profile.read_bytes())
        self.uninstall()
        self.assertEqual(self.profile.read_bytes(), previous)

    def test_interrupted_baseline_registration_preserves_both_old_files_and_original_state(self):
        self.baseline.write_bytes(self.registered)
        old_rules = self.agents.read_text().replace("当前工具实际可用", "当前 Codex 实际可用")
        self.agents.write_text(old_rules)
        original = {p: p.read_bytes() for p in (self.config, self.agents, self.baseline)}
        script = self.root / "baseline/apply.py"
        source = script.read_text()
        script.write_text(source.replace("    atomic_write(state_path, new_state)",
                                         '    raise OSError("simulated final write failure")'))
        result = self.bootstrap(ok=False)
        self.assertIn("simulated final write failure", result.stderr)
        for path, data in original.items():
            self.assertEqual(path.read_bytes(), data)
        script.write_text(source)
        self.bootstrap()
        self.assertTrue((self.skills / "rdkit/SKILL.md").is_file())

    def test_interrupted_migration_preserves_a_concurrent_personal_edit(self):
        script = self.root / "baseline/apply.py"
        script.write_text(script.read_text().replace(
            "    atomic_write(state_path, new_state)\n    report = ",
            '    config.write_bytes(config.read_bytes() + b"# concurrent edit")\n'
            '    raise OSError("simulated concurrent edit")\n    report = '))
        result = self.bootstrap(ok=False)
        self.assertIn("simulated concurrent edit", result.stderr)
        self.assertTrue(self.config.read_bytes().endswith(b"# concurrent edit"))
        self.assertFalse(self.baseline.exists())
