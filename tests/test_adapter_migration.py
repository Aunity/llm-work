"""Bootstrap a new checkout with the previous multi-CLI registrations still in place."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import checkout


class AdapterMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.old, self.env = checkout(self.base)
        self.root = self.base / "llm-work-src"
        self.home = Path(self.env["WORKSTYLE_HOME"])
        self.codex = self.base / "user/.codex"
        # Fault injection rewrites temporary modules twice within a single second.
        self.env.update(HOME=str(self.codex.parent), CODEX_HOME=str(self.codex), PYTHONDONTWRITEBYTECODE="1")
        if sys.version_info < (3, 11):
            import tomli
            self.env["PYTHONPATH"] = str(Path(tomli.__file__).resolve().parents[1])
        self.bindir = self.codex.parent / ".local/bin"
        self.link = self.bindir / "llm-work"
        self.legacy = self.bindir / "workstyle"
        self.records = self.home / "installs"
        self.plugins = self.home / "plugins"
        self.backups = self.home / "backups"

    def invoke(self, script, *args, ok=True):
        result = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=self.base,
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def previous(self, *names, live=False):
        for name in names:
            self.invoke(self.old / "workflow/adapter_install.py", "--harness", name)
            # Pre-update releases did not record installation options.
            path = self.records / (name + ".json")
            state = json.loads(path.read_bytes())
            state.pop("options", None)
            path.write_bytes(json.dumps(state).encode() + b"\r\n")
        if live:
            shutil.copytree(self.old, self.root)
        else:
            self.old.rename(self.root)

    def bootstrap(self, *args, name="all", ok=True):
        return self.invoke(self.root / "workflow/bootstrap.py", "--harness", name, "--skip-deps", *args, ok=ok)

    @staticmethod
    def snapshot(directory):
        return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*") if p.is_file()}

    def test_retry_keeps_codex_and_selection_and_refreshes_both_plugins_once(self):
        self.previous("codex", "claude", "cursor")
        self.invoke(self.root / "workflow/install.py")
        self.invoke(self.root / "baseline/apply.py")
        selection = self.home / "settings.json"
        selection.write_bytes(b'{"harness": "cursor", "private": 7}\n')
        settings = selection.read_bytes()
        before = self.snapshot(self.records)
        plugins = self.snapshot(self.plugins)
        config = {p: p.read_bytes() for p in (self.codex / "config.toml", self.codex / "workstyle.config.toml",
                                             self.codex / "baseline-install.json")}
        self.bootstrap()
        self.assertEqual(self.link.resolve(strict=True), self.root / "bin/llm-work")
        backup, = self.backups.glob("checkout-*")
        self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.snapshot(backup / "installs"), before)
        self.assertEqual(self.snapshot(backup / "plugins"), plugins)
        self.assertEqual(json.loads((backup / "links.json").read_bytes()), {"llm-work": str(self.old / "bin/llm-work")})
        for path in (backup / "installs").iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            state = json.loads((self.records / path.name).read_bytes())
            self.assertEqual(state["root"], str(self.root))
            self.assertFalse(state["options"]["workflow_only"])
        for mcp in ("claude/.mcp.json", "cursor/mcp.json"):
            self.assertNotIn(str(self.old), (self.plugins / mcp).read_text())
            self.assertIn(str(self.root), (self.plugins / mcp).read_text())
        self.bootstrap("--migrate-adapters")
        self.invoke(self.link, "update", "--no-pull", "--skip-deps")
        self.assertEqual(list(self.backups.iterdir()), [backup])
        self.assertEqual(selection.read_bytes(), settings)
        for path, data in config.items():
            self.assertEqual(path.read_bytes(), data)
        for name in ("codex", "cursor", "claude"):
            self.invoke(self.root / "workflow/adapter_install.py", "--harness", name, "--uninstall")
            self.assertEqual(os.path.lexists(self.link), name != "claude")
        self.assertEqual(self.snapshot(backup / "plugins"), plugins)

    def test_missing_launcher_and_only_codex_registration(self):
        self.previous("codex")
        self.link.unlink()
        self.bootstrap("--workflow-only", name="codex")
        self.assertEqual(self.link.resolve(strict=True), self.root / "bin/llm-work")
        self.assertFalse((self.codex / "config.toml").exists())

    def test_before_command_rename_migrates_the_exact_registered_link_only(self):
        self.previous("claude")
        self.link.unlink()
        self.legacy.symlink_to(self.old / "bin/workstyle")
        self.bootstrap(name="claude")
        self.assertFalse(os.path.lexists(self.legacy))
        backup, = self.backups.glob("checkout-*")
        self.assertEqual(json.loads((backup / "links.json").read_text()), {"workstyle": str(self.old / "bin/workstyle")})

    def test_live_checkout_requires_explicit_transfer_and_direct_commands_are_strict(self):
        self.previous("claude", live=True)
        old = self.snapshot(self.home)
        self.assertIn("--migrate-adapters", self.bootstrap("--update", name="claude", ok=False).stderr)
        for action in ("--uninstall", "--check", "--update"):
            self.invoke(self.root / "workflow/adapter_install.py", "--harness", "claude", action, ok=False)
        self.assertEqual(self.snapshot(self.home), old)
        self.assertEqual(self.link.resolve(), self.old / "bin/llm-work")
        self.bootstrap("--migrate-adapters", name="claude")
        self.assertEqual(self.link.resolve(), self.root / "bin/llm-work")
        self.assertTrue((self.old / "bin/llm-work").is_file())

    def test_changed_bin_requires_transfer_and_never_edits_original_directory(self):
        self.previous("cursor")
        new = self.base / "new bin"
        self.bootstrap("--bin-dir", new, name="cursor", ok=False)
        self.assertFalse(new.exists())
        self.bootstrap("--bin-dir", new, "--migrate-adapters", name="cursor")
        self.assertEqual(os.readlink(self.link), str(self.old / "bin/llm-work"))
        self.assertEqual((new / "llm-work").resolve(), self.root / "bin/llm-work")

    def test_unselected_or_edited_plugin_blocks_the_entire_migration_before_codex(self):
        self.previous("codex", "claude", "cursor")
        self.assertIn("--harness all", self.bootstrap("--migrate-adapters", name="codex", ok=False).stderr)
        (self.plugins / "cursor/rules.md").write_text("private\n")
        old = self.snapshot(self.home)
        self.assertIn("locally edited", self.bootstrap("--migrate-adapters", "--update", ok=False).stderr)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.snapshot(self.home), old)
        self.assertEqual(os.readlink(self.link), str(self.old / "bin/llm-work"))

    def test_bad_records_and_foreign_commands_never_authorize_replacement(self):
        self.previous("codex")
        record = self.records / "codex.json"
        data = record.read_bytes()
        for changes in ({"root": "../other"}, {"root": 7}, {"harness": "cursor"}, {"files": {"a": 1}}):
            record.write_text(json.dumps({**json.loads(data), **changes}))
            before = record.read_bytes()
            self.assertIn("Invalid installation", self.bootstrap("--migrate-adapters", ok=False).stderr)
            self.assertEqual(record.read_bytes(), before)
        record.write_bytes(data)
        record.rename(self.base / "elsewhere")
        record.symlink_to(self.base / "elsewhere")
        self.bootstrap("--migrate-adapters", ok=False)
        record.unlink()
        (self.base / "elsewhere").rename(record)
        self.link.unlink()
        self.link.write_text("personal")
        self.bootstrap("--migrate-adapters", ok=False)
        self.assertEqual(self.link.read_text(), "personal")
        self.link.unlink()
        self.link.symlink_to(self.base / "unrelated/bin/llm-work")
        self.bootstrap("--migrate-adapters", ok=False)
        self.assertEqual(os.readlink(self.link), str(self.base / "unrelated/bin/llm-work"))
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.backups.exists())
        self.assertEqual(record.read_bytes(), data)

    def test_failure_writing_registration_restores_shared_link_and_plugin_before_retry(self):
        self.previous("claude")
        originals, plugins = self.snapshot(self.records), self.snapshot(self.plugins)
        script = self.root / "workflow/adapter_install.py"
        code = script.read_text()
        line = "atomic_write(state_path, json_bytes(metadata))"
        self.assertIn(line, code)
        script.write_text(code.replace(line, 'raise OSError("injected registration failure")'))
        self.assertIn("injected registration failure", self.bootstrap(name="claude", ok=False).stderr)
        self.assertEqual(os.readlink(self.link), str(self.old / "bin/llm-work"))
        self.assertEqual(self.snapshot(self.records), originals)
        self.assertEqual(self.snapshot(self.plugins), plugins)
        script.write_text(code)
        self.bootstrap(name="claude")
        self.assertEqual(self.link.resolve(), self.root / "bin/llm-work")

    def test_missing_plugin_does_not_allow_corrupt_fingerprints_to_claim_launcher(self):
        self.previous("cursor")
        shutil.rmtree(self.plugins / "cursor")
        path = self.records / "cursor.json"
        original = json.loads(path.read_bytes())
        for files in ({".cursor-plugin/plugin.json": None},
                      {**original["files"], "mcp.json": {"sha256": "x", "mode": 420}},
                      {**original["files"], "../other": original["files"]["mcp.json"]}):
            path.write_text(json.dumps({**original, "files": files}))
            self.bootstrap("--migrate-adapters", name="cursor", ok=False)
            self.assertFalse(self.backups.exists())
            self.assertEqual(os.readlink(self.link), str(self.old / "bin/llm-work"))
        path.write_text(json.dumps(original))
        self.bootstrap(name="cursor")
        self.assertTrue((self.plugins / "cursor/mcp.json").exists())

    def test_kill_while_registering_a_later_plugin_does_not_block_retry(self):
        self.previous("codex", "claude", "cursor")
        original = self.snapshot(self.plugins / "cursor")
        script = self.root / "workflow/adapter_install.py"
        code = script.read_text()
        line = "atomic_write(state_path, json_bytes(metadata))"
        self.assertIn(line, code)
        script.write_text(code.replace(line, "if harness == 'cursor': os._exit(77)\n        " + line))
        self.assertEqual(self.bootstrap(ok=False).returncode, 77)
        self.assertEqual(json.loads((self.records / "claude.json").read_text())["root"], str(self.root))
        self.assertEqual(json.loads((self.records / "cursor.json").read_text())["root"], str(self.old))
        refused = self.invoke(self.root / "workflow/adapter_install.py", "--harness", "claude", "--uninstall", ok=False)
        self.assertIn("another checkout", refused.stderr)
        script.write_text(code)
        self.bootstrap()
        self.assertEqual(self.snapshot(next(self.backups.glob("checkout-*/plugins/cursor"))), original)
        self.invoke(self.link, "update", "--dry-run", "--no-pull", "--skip-deps")

    def test_stop_after_writing_state_allows_rebuild_without_trusting_unknown_files(self):
        self.previous("claude")
        script = self.root / "workflow/adapter_install.py"
        code = script.read_text()
        script.write_text(code.replace("stage.rename(bundle)", "os._exit(78)"))
        self.assertEqual(self.bootstrap(name="claude", ok=False).returncode, 78)
        self.assertEqual(json.loads((self.records / "claude.json").read_text())["root"], str(self.root))
        script.write_text(code)
        bundle = self.plugins / "claude"
        self.assertFalse(bundle.exists())
        bundle.mkdir()
        (bundle / "custom").write_text("keep")
        self.bootstrap(name="claude", ok=False)
        self.assertEqual((bundle / "custom").read_text(), "keep")
        bundle.rename(self.base / "outside")
        self.bootstrap(name="claude")
        self.assertTrue((bundle / ".mcp.json").is_file())
