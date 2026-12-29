"""Exercise installed llm-work against local Git branches and inert CLI runtimes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import checkout, ROOT


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root, self.env = checkout(self.base)
        self.env = {key: value for key, value in self.env.items() if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
                        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org")
        self.project = self.base / "active project"
        self.project.mkdir()
        self.home = Path(self.env["WORKSTYLE_HOME"])
        self.codex = self.base / "original codex"
        self.env["CODEX_HOME"] = str(self.base / "other codex")
        self.bindir = self.base / "my bin"
        self.upstream = self.base / "local upstream"
        shutil.copy2(ROOT / ".gitignore", self.root)
        self.git(self.root, "init", "-b", "main")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-m", "installed version")
        self.git(self.base, "clone", str(self.root), str(self.upstream))
        self.git(self.root, "remote", "add", "origin", str(self.upstream))
        self.git(self.root, "fetch", "origin")
        self.git(self.root, "branch", "--set-upstream-to=origin/main")
        self.initial = self.git(self.root, "rev-parse", "HEAD")

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, text=True, check=True,
                              capture_output=True).stdout.strip()

    def install(self, harness, *args):
        result = subprocess.run([sys.executable, str(self.root / "workflow/bootstrap.py"), "--skip-deps",
                                 "--harness", harness, "--bin-dir", str(self.bindir), "--codex-home",
                                 str(self.codex), *map(str, args)], env=self.env, cwd=self.base,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def launch(self, *args, ok=True, legacy=False, env=None):
        name = "codex-work" if legacy else "llm-work"
        script = self.bindir / name
        if not script.exists():
            script = self.root / "bin" / name
        result = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=self.project,
                                env=env or self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def advance(self, new_template=False):
        rules = self.upstream / "workflow/core.md"
        rules.write_text(rules.read_text() + "\nUpdated instructions.\n")
        if new_template:
            template = self.upstream / "workflow/profile.template.toml"
            template.write_text(template.read_text().replace("tool_timeout_sec = 120", "tool_timeout_sec = 125")
                                + "\n# next repository version\n")
        version = self.upstream / "workflow/harnesses.py"
        version.write_text(version.read_text().replace("1.1.0-beta.2", "1.2.0"))
        self.git(self.upstream, "commit", "-am", "updated source")
        return self.git(self.upstream, "rev-parse", "HEAD")

    def test_version_and_update_follow_link_not_caller_git_environment(self):
        self.install("claude")
        self.git(self.project, "init", "-b", "other")
        (self.project / "private").write_text("caller contents")
        self.git(self.project, "add", "private")
        before = (self.project / ".git/index").read_bytes()
        env = {**self.env, "GIT_DIR": str(self.project / ".git"), "GIT_WORK_TREE": str(self.project),
               "GIT_INDEX_FILE": str(self.project / ".git/index")}
        expected = self.git(self.root, "rev-parse", "--short=7", "HEAD")
        for flag in ("version", "-V", "-v", "--version"):
            self.assertEqual(self.launch(flag, env=env).stdout, f"llm-work 1.1.0-beta.2 ({expected})\n")
        latest = self.advance()
        report = self.launch("update", "--skip-deps", env=env)
        self.assertIn(f"llm-work 1.2.0 ({latest[:7]}", report.stdout)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), latest)
        self.assertEqual((self.project / ".git/index").read_bytes(), before)
        self.assertEqual((self.project / "private").read_text(), "caller contents")
        self.assertFalse((self.project / ".workstyle").exists())
        self.assertIn("Updated instructions.", (self.home / "plugins/claude/rules.md").read_text())
        manifest = self.home / "plugins/claude/.claude-plugin/plugin.json"
        self.assertEqual(json.loads(manifest.read_text())["version"], "1.2.0")
        self.launch("update", "--skip-deps")
        self.assertEqual(len(list((self.home / "backups").glob("*/claude"))), 1)

    def test_dry_run_preserves_mixed_installations_without_contacting_upstream(self):
        browser = self.base / "custom browser"
        shutil.copy2(self.base / "runtime/chromium", browser)
        self.install("cursor", "--workflow-only", "--browser-executable", browser)
        self.install("codex", "--workflow-only")
        self.install("claude")
        settings = (self.home / "settings.json").read_bytes()
        self.git(self.root, "remote", "set-url", "origin", str(self.base / "missing"))
        before = {p: p.stat().st_mtime_ns for p in self.home.rglob("*")}
        plan = json.loads(self.launch("update", "--dry-run").stdout)
        self.assertEqual(Path(plan["cwd"]), self.root)
        self.assertEqual(plan["fast_forward"], ["refs/heads/main", "origin", "refs/heads/main"])
        commands = {argv[argv.index("--harness")+1]: argv for argv in plan["commands"]}
        self.assertEqual(set(commands), {"claude", "codex", "cursor"})
        self.assertIn(str(browser), commands["cursor"])
        self.assertIn(str(self.codex), commands["codex"])
        self.assertNotIn("--workflow-only", commands["claude"])
        self.assertEqual(sum("--skip-deps" not in cmd for cmd in commands.values()), 1)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.home.rglob("*")})
        self.launch("update", ok=False)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.home.rglob("*")})
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)
        rules = self.root / "workflow/core.md"
        rules.write_text(rules.read_text() + "\nNew local rules.\n")
        self.launch("update", "--no-pull")
        self.assertIn("New local rules.", (self.codex / "workstyle.config.toml").read_text())
        self.assertFalse((self.codex / "config.toml").exists())
        self.assertFalse(Path(self.env["CODEX_HOME"]).exists())
        self.assertEqual((self.home / "settings.json").read_bytes(), settings)
        self.assertIn(str(browser), (self.home / "plugins/cursor/mcp.json").read_text())
        for name, count in (("cursor", 5), ("claude", 14)):
            plugin = self.home / "plugins" / name
            self.assertEqual(len(list((plugin / "skills").iterdir())), count)
            self.assertIn("New local rules.", (plugin / "rules.md").read_text())
        self.assertEqual(list(self.project.iterdir()), [])

    def test_single_adapter_update_legacy_command_and_rollback(self):
        self.install("claude")
        self.install("codex")
        self.install("cursor")
        config = self.codex / "config.toml"
        config.write_text('model = "personal"\n' + config.read_text())
        original = config.read_bytes()
        claude = self.home / "plugins/claude/rules.md"
        previous = claude.read_bytes()
        self.advance()
        self.launch("--harness", "claude", "update", "--skip-deps")
        self.assertNotEqual(claude.read_bytes(), previous)
        self.assertEqual((self.home / "plugins/cursor/rules.md").read_bytes(), previous)
        profile = self.codex / "workstyle.config.toml"
        self.assertNotIn("Updated instructions.", profile.read_text())
        self.launch("update", "--skip-deps", legacy=True)
        self.assertIn("Updated instructions.", profile.read_text())
        self.assertEqual(config.read_bytes(), original)
        self.git(self.root, "switch", "--detach", self.initial)
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertEqual(claude.read_bytes(), previous)
        self.assertNotIn("Updated instructions.", profile.read_text())
        self.assertEqual(config.read_bytes(), original)

    def test_dirty_detached_untracked_and_no_upstream_stop_before_updating(self):
        self.install("claude")
        self.advance()
        new = self.root / "personal"
        new.write_bytes(b"mine")
        self.assertIn("local changes", self.launch("update", ok=False).stderr)
        self.assertEqual(new.read_bytes(), b"mine")
        new.unlink()
        rules = self.root / "workflow/core.md"
        old = rules.read_bytes()
        rules.write_bytes(old + b"\nlocal edit\n")
        self.assertIn("-dirty", self.launch("version").stdout)
        self.assertIn("local changes", self.launch("update", ok=False).stderr)
        self.assertTrue(rules.read_bytes().endswith(b"local edit\n"))
        rules.write_bytes(old)
        self.git(self.root, "branch", "--unset-upstream")
        self.assertIn("upstream", self.launch("update", ok=False).stderr)
        self.git(self.root, "switch", "--detach")
        self.assertIn("Detached", self.launch("update", ok=False).stderr)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)
        self.assertFalse((self.home / "backups").exists())

    def test_diverged_branch_is_not_merged(self):
        self.install("cursor")
        self.advance()
        self.git(self.root, "commit", "--allow-empty", "-m", "local work")
        before = self.git(self.root, "rev-parse", "HEAD")
        self.assertIn("fast-forward", self.launch("update", ok=False).stderr)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), before)
        self.assertFalse((self.home / "backups").exists())

    def test_another_fetch_does_not_change_the_update_target(self):
        self.install("cursor")
        expected = self.advance()
        self.git(self.upstream, "switch", "-c", "unrelated")
        self.git(self.upstream, "commit", "--allow-empty", "-m", "another branch")
        # Simulate an editor fetching a second branch just after our fetch.
        real_git = shutil.which("git")
        wrapper = self.base / "runtime/git"
        wrapper.write_text(f"""#!/usr/bin/env python3
import subprocess, sys
git = {real_git!r}
result = subprocess.run([git, *sys.argv[1:]])
if result.returncode == 0 and 'fetch' in sys.argv:
    subprocess.run([git, 'fetch', 'origin', 'refs/heads/unrelated'], check=True)
sys.exit(result.returncode)
""")
        wrapper.chmod(0o755)
        self.launch("update", "--skip-deps")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), expected)

    def test_deleted_codex_service_is_not_silently_reinstalled(self):
        self.install("codex")
        self.advance()
        config = self.codex / "config.toml"
        original = config.read_text()
        start = original.index("[mcp_servers.context7]")
        edited = original[:start] + original[original.index("[mcp_servers.", start + 1):]
        config.write_text(edited)
        self.assertIn("baseline", self.launch("update", "--skip-deps", ok=False).stderr)
        self.assertEqual(config.read_text(), edited)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)

    def test_codex_preferences_survive_preflight_update_repeat_and_rollback(self):
        self.install("codex", "--workflow-only")
        self.install("claude")
        profile = self.codex / "workstyle.config.toml"
        state = self.codex / "workstyle-install.json"
        original = profile.read_bytes()
        # Match a legacy installation, which recorded only the pristine digest and root.
        saved = json.loads(state.read_text())
        state.write_text(json.dumps({k: saved[k] for k in ("root", "profile_sha256")}))
        personal = original.replace(b'"xhigh"', b'"medium"  # my choice', 1)
        personal = personal.replace(b"[mcp_servers.", b'model = "my-model"\n[mcp_servers.', 1)
        personal += ('\n[tui]\nsidebar_width_percent = 25\n\n[projects."/sample/项目 with spaces"]\n'
                     'trust_level = "trusted"\n').encode()
        profile.write_bytes(personal)
        latest = self.advance()
        old_state = state.read_bytes()
        plan = json.loads(self.launch("update", "--dry-run").stdout)
        self.assertEqual(len(plan["commands"]), 2)
        self.assertEqual(state.read_bytes(), old_state)
        self.assertEqual(profile.read_bytes(), personal)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)
        self.launch("update", "--skip-deps")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), latest)
        updated = profile.read_bytes()
        self.assertIn(b"Updated instructions.", updated)
        self.assertEqual(updated.replace(b"\\nUpdated instructions.\\n", b""), personal)
        self.assertNotIn("my-model", state.read_text())
        self.assertNotIn("trusted", state.read_text())
        self.assertFalse((self.codex / "config.toml").exists())
        self.launch("update", "--skip-deps")
        self.assertEqual(profile.read_bytes(), updated)
        backups = list((self.codex / "backups").glob("*/workstyle.config.toml"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), personal)
        self.git(self.root, "switch", "--detach", self.initial)
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertEqual(profile.read_bytes(), personal)
        uninstall = subprocess.run([sys.executable, str(self.root / "workflow/install.py"), "--uninstall",
                                    "--codex-home", str(self.codex), "--bin-dir", str(self.bindir)],
                                   env=self.env, capture_output=True, text=True)
        self.assertNotEqual(uninstall.returncode, 0)
        self.assertEqual(profile.read_bytes(), personal)

    def test_codex_tui_preference_alone_and_mixed_conflicts(self):
        self.install("codex")
        profile = self.codex / "workstyle.config.toml"
        original = profile.read_bytes()
        personal = original + b'\n[tui]\nsidebar_width_percent = 25\n'
        profile.write_bytes(personal)
        self.launch("update", "--dry-run")
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertEqual(profile.read_bytes(), personal)
        self.assertFalse(list((self.codex / "backups").glob("workstyle-*")))
        self.advance()
        for edited in (personal.replace(b'developer_instructions = "', b'developer_instructions = "mine '),
                       personal.replace(b'required = false', b'required = true', 1),
                       personal.replace(b'required = false', b'required = 0', 1),
                       personal.replace(b'"on-request"', b'"never"'),
                       personal.replace(b'"workspace-write"', b'"danger-full-access"'),
                       personal + b'[mcp_servers.extra]\nurl = "https://example.org"\n',
                       personal + b'[projects.sample]\nother = true\n',
                       personal + b'[unexpected]\nextra = true\n',
                       personal + b'[tui]\ninvalid = true\n'):
            self.assertNotEqual(edited, personal)
            profile.write_bytes(edited)
            self.assertIn("edited", self.launch("update", "--skip-deps", ok=False).stderr)
            self.assertEqual(profile.read_bytes(), edited)
            self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)
            direct = subprocess.run([sys.executable, str(self.root / "workflow/install.py"), "--update",
                                     "--codex-home", str(self.codex), "--bin-dir", str(self.bindir)],
                                    env=self.env, capture_output=True, text=True)
            self.assertNotEqual(direct.returncode, 0)
            self.assertNotIn("Traceback", direct.stderr)
            self.assertEqual(profile.read_bytes(), edited)

    def test_personal_model_and_project_trust_survive_browser_change(self):
        self.install("codex", "--workflow-only")
        profile = self.codex / "workstyle.config.toml"
        model = b'model = "personal"\n' + profile.read_bytes()
        profile.write_bytes(model)
        self.launch("update", "--dry-run")
        browser = self.base / "alternate browser"
        shutil.copy2(self.base / "runtime/chromium", browser)
        self.install("codex", "--workflow-only", "--update", "--browser-executable", browser)
        expected = model.replace(bytes(self.base / "runtime/chromium"), bytes(browser))
        self.assertNotEqual(expected, model)
        self.assertEqual(profile.read_bytes(), expected)
        trust = expected.split(b"\n", 1)[1] + b'\n[projects."/example"]\ntrust_level = "untrusted"\n'
        profile.write_bytes(trust)
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertEqual(profile.read_bytes(), trust)
        state = self.codex / "workstyle-install.json"
        saved = json.loads(state.read_text())
        for invalid in ({**saved, "root": str(self.project)}, {**saved, "profile_sha256": "invalid"}, {}):
            state.write_text(json.dumps(invalid))
            self.assertIn("edited", self.launch("update", "--dry-run", ok=False).stderr)
            self.assertEqual(profile.read_bytes(), trust)

    def test_crlf_preferences_survive_rule_update(self):
        self.install("codex", "--workflow-only")
        profile = self.codex / "workstyle.config.toml"
        personal = (profile.read_bytes() + b'\n[tui]\nsidebar_width_percent = 32\n').replace(b"\n", b"\r\n")
        profile.write_bytes(personal)
        self.advance()
        self.launch("update", "--skip-deps")
        self.assertEqual(profile.read_bytes().replace(b"\\nUpdated instructions.\\n", b""), personal)

    def test_template_changes_with_preferences_and_rollback(self):
        self.install("codex", "--workflow-only")
        profile = self.codex / "workstyle.config.toml"
        personal = (profile.read_bytes().replace(b'"xhigh"', b'"high"  # preference', 1)
                    + b'\n[tui]\nsidebar_width_percent = 22\n')
        profile.write_bytes(personal)
        self.advance(new_template=True)
        self.launch("update", "--dry-run")
        self.launch("update", "--skip-deps")
        expected = personal.replace(b"tool_timeout_sec = 120", b"tool_timeout_sec = 125")
        expected = expected.replace(b"\n[tui]", b"\n# next repository version\n\n[tui]")
        self.assertEqual(profile.read_bytes().replace(b"\\nUpdated instructions.\\n", b""), expected)
        self.launch("update", "--no-pull", "--skip-deps")
        self.git(self.root, "switch", "--detach", self.initial)
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertEqual(profile.read_bytes(), personal)

    def test_local_edits_and_missing_ownership_stop_before_git_or_install(self):
        self.install("all")
        self.advance()
        for path in (self.codex / "workstyle.config.toml", self.home / "plugins/cursor/rules.md"):
            old = path.read_bytes()
            path.write_bytes(old + b"\nprivate edits\n")
            self.assertIn("edited", self.launch("update", ok=False).stderr)
            self.assertEqual(path.read_bytes(), old + b"\nprivate edits\n")
            self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)
            path.write_bytes(old)
        state = self.home / "installs/claude.json"
        metadata = json.loads(state.read_text())
        metadata["root"] = str(self.project)
        state.write_text(json.dumps(metadata))
        self.assertIn("another checkout", self.launch("update", ok=False).stderr)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.initial)

    def test_legacy_install_requires_one_explicit_registration(self):
        self.install("codex", "--workflow-only")
        state = self.home / "installs/codex.json"
        metadata = json.loads(state.read_text())
        metadata.pop("options")
        state.write_text(json.dumps(metadata))
        self.assertIn("bootstrap.py --harness codex --update", self.launch("update", ok=False).stderr)
        self.assertFalse((self.codex / "config.toml").exists())
        self.install("codex", "--workflow-only", "--update")
        subprocess.run([sys.executable, str(self.root / "workflow/adapter_install.py"), "--harness", "codex",
                        "--bin-dir", str(self.bindir)], check=True, env=self.env, capture_output=True)
        self.launch("update", "--skip-deps")
        self.assertFalse((self.codex / "config.toml").exists())

    def test_no_install_and_invalid_arguments_do_not_install_or_launch(self):
        self.assertIn("No registered", self.launch("update", ok=False).stderr)
        self.assertIn("not installed", self.launch("update", "--harness", "claude", ok=False).stderr)
        for flags in (("update", "-C", "."), ("update", "path"), ("update", "--request", "work"),
                      ("update", "--local"), ("update", "--last"), ("update", "--mcp"),
                      ("work", "--no-pull"), ("doctor", "--skip-deps")):
            self.assertEqual(self.launch(*flags, ok=False).returncode, 2)
        self.assertFalse(self.home.exists())
        self.assertEqual(list(self.project.iterdir()), [])

    def test_failed_bootstrap_reports_partial_update_and_can_retry_without_git(self):
        self.install("cursor")
        target = self.advance()
        package = self.root / "workflow/browser/node_modules/@playwright/mcp/package.json"
        original = package.read_bytes()
        package.write_text('{"version":"0"}')
        failed = self.launch("update", "--skip-deps", ok=False)
        self.assertIn("Update incomplete", failed.stderr)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), target)
        self.assertNotIn("Updated instructions.", (self.home / "plugins/cursor/rules.md").read_text())
        package.write_bytes(original)
        (self.root / ".git").rename(self.base / "saved git directory")
        self.assertIn("No Git checkout", self.launch("update", ok=False).stderr)
        self.launch("update", "--no-pull", "--skip-deps")
        self.assertIn("Updated instructions.", (self.home / "plugins/cursor/rules.md").read_text())
