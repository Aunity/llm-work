"""Preflight the shared launcher and all old registrations before bootstrap writes anything."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tempfile

from adapter_install import checked_plugin, json_bytes, registration, safe_home
from harnesses import HARNESSES, ROOT
from install import atomic_write


@dataclass
class Migration:
    records: dict
    links: dict
    backup: Path | None = None

    def save(self, home):
        """Do this once, after the Codex checks, before moving the shared entry point."""
        safe_home(home)
        backups = home / "backups"
        backups.mkdir(exist_ok=True)
        self.backup = Path(tempfile.mkdtemp(prefix="checkout-", dir=backups))
        (self.backup / "installs").mkdir()
        for name, data in self.records.items():
            path = home / "installs" / (name + ".json")
            if path.is_symlink() or path.read_bytes() != data:
                raise RuntimeError("Installation record changed during migration: " + str(path))
            atomic_write(self.backup / "installs" / path.name, data)
        atomic_write(self.backup / "links.json", json_bytes(self.links))
        print("Previous adapter registrations and launcher targets:", self.backup, flush=True)


def missing_checkout(root):
    try:
        root.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        pass  # Inaccessible paths are not evidence that the checkout has gone away.
    return False


def valid_plugin_record(name, files):
    # During an interrupted move the previous bundle can already be in the
    # private backup. Validate the record even if there is no tree to compare.
    required = {f".{name}-plugin/plugin.json", "rules.md", ".mcp.json" if name == "claude" else "mcp.json"}
    if not required.issubset(files):
        return False
    for key, entry in files.items():
        path = Path(key)
        if (not path.parts or path.is_absolute() or ".." in path.parts or str(path) != key or "\0" in key
                or not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str)
                or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])
                or type(entry.get("mode")) is not int or not 0 <= entry["mode"] <= 0o7777):
            return False
    return True


def plan_migration(home, harnesses, bindir, *, explicit=False):
    safe_home(home)
    states = {name: registration(home, name) for name in HARNESSES}
    foreign = {name: state for name, state in states.items() if state and state["root"] != str(ROOT)}
    if not foreign:
        return None
    if foreign.keys() - set(harnesses):
        raise RuntimeError("Another checkout owns registrations outside this selection. "
                           "Migrate all registered tools together with --harness all.")

    records, roots = {}, set()
    for name in harnesses:
        state = states[name]
        checked_plugin(home, name, state)
        if not state:
            continue
        same_bin = state["bin_dir"] == str(bindir)
        if name not in foreign:
            if not same_bin:
                raise RuntimeError("Use the original --bin-dir for this installation: " + state["bin_dir"])
            continue
        root = Path(state["root"])
        if name != "codex" and not valid_plugin_record(name, state["files"]):
            raise RuntimeError("Invalid plugin installation metadata for " + name)
        if not explicit and (not same_bin or not missing_checkout(root)):
            raise RuntimeError(f"Installation belongs to another checkout: {name}. "
                               "To transfer these registrations to this checkout, use --migrate-adapters.")
        if same_bin:
            roots.add(root)
        path = home / "installs" / (name + ".json")
        records[name] = path.read_bytes()
        if json.loads(records[name]) != state:
            raise RuntimeError("Installation record changed during migration: " + str(path))

    links = {}
    for name in ("llm-work", "workstyle"):
        link = bindir / name
        if not os.path.lexists(link):
            continue
        target = os.readlink(link) if link.is_symlink() else None
        # A matching filename alone never authorizes changing a command. Do not
        # follow a chain of symlinks into somebody else's executable.
        if target in {str(root / "bin" / name) for root in roots}:
            links[name] = target
        elif name == "llm-work" and not (target and link.resolve() == ROOT / "bin/llm-work"):
            raise RuntimeError("Existing launcher left untouched: " + str(link))
    return Migration(records, links)
