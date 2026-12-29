#!/usr/bin/env python3
"""Install or update owned Workstyle files without overwriting local edits."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

from harnesses import load_json
from legacy import parse_toml, previous_root, restore_baseline

ROOT = Path(__file__).resolve().parent.parent
SKILLS = {
    "workstyle-task": ROOT / "workflow/skills/workstyle-task",
    **{name: ROOT / "workflow/upstream" / name for name in
       ["prototype", "retro", "teach", "writing-for-agents"]},
}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def atomic_write(path, value):
    temporary = path.with_name(path.name + ".workstyle-" + secrets.token_hex(4))
    with temporary.open("xb") as stream:
        os.chmod(temporary, 0o600)
        stream.write(value)
    temporary.replace(path)


def profile_template():
    return (ROOT / "workflow/profile.template.toml").read_text(encoding="utf-8")


def profile_text(browser_executable=None, template=None):
    node = shutil.which("node")
    cli = ROOT / "workflow/browser/node_modules/@playwright/mcp/cli.js"
    if not node or not cli.is_file():
        raise RuntimeError("Node and the pinned browser package are required; run python3 workflow/bootstrap.py")
    if browser_executable is None:
        # The installed Playwright knows its revision, OS and configured cache path.
        probe = subprocess.run([node, "-e", "console.log(require('playwright').chromium.executablePath())"],
                               cwd=ROOT / "workflow/browser", capture_output=True, text=True, timeout=30)
        if probe.returncode:
            raise RuntimeError("Cannot locate pinned Chromium; run python3 workflow/bootstrap.py")
        browser_executable = Path(probe.stdout.strip())
    browser_executable = browser_executable.expanduser().resolve()
    if not browser_executable.is_file() or not os.access(browser_executable, os.X_OK):
        raise RuntimeError("Chromium is missing or not executable; run python3 workflow/bootstrap.py")
    return render_profile(profile_template() if template is None else template,
                          node, str(cli), str(browser_executable),
                          (ROOT / "workflow/core.md").read_text(encoding="utf-8"))


def render_profile(text, node, cli, browser, core, root=ROOT):
    for key, value in {"NODE": node, "BROWSER_CLI": cli, "CHROME": browser, "CORE": core}.items():
        text = text.replace("@" + key + "@", json.dumps(value))
    return text.replace("@SOURCE@", str(root / "workflow/profile.template.toml"))


def refresh_generated_lines(previous, original, rendered):
    """Apply upstream edits only to unchanged parts of the installed profile."""
    if b"\r\n" in previous:
        original = original.replace(b"\n", b"\r\n")
        rendered = rendered.replace(b"\n", b"\r\n")
    local = previous.splitlines(keepends=True)
    old = original.splitlines(keepends=True)
    new = rendered.splitlines(keepends=True)
    # Map the pristine lines to their current positions, skipping local additions.
    positions = {i + k: j + k for i, j, size in SequenceMatcher(None, old, local, autojunk=False).get_matching_blocks()
                 for k in range(size)}
    edits = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    for action, start, end, first, last in reversed(edits):
        if action == "equal":
            continue
        if action == "insert":
            offset = positions[start - 1] + 1 if start else 0
        else:
            offset = positions[start]
        stop = offset + end - start
        if local[offset:stop] != old[start:end]:
            raise ValueError("Overlapping local and upstream profile edits")
        local[offset:stop] = new[first:last]
    return b"".join(local)


def legacy_original(current, previous, rendered):
    """Rebuild an unregistered profile only from known releases and matching paths."""
    browser = current["mcp_servers"]["workstyle_browser"]
    root = previous_root(browser)
    node = Path(browser["command"])
    header = f"# Workstyle managed profile. Source: {root / 'workflow/profile.template.toml'}".encode()
    chrome = Path(browser["args"][-1])
    if (not node.is_absolute() or node.name not in {"node", "node.exe"} or ".." in node.parts
            or not chrome.is_absolute() or ".." in chrome.parts or previous.splitlines().count(header) != 1):
        raise ValueError
    if rendered and str(chrome) != parse_toml(rendered)["mcp_servers"]["workstyle_browser"]["args"][-1]:
        # Playwright revisions move between installations. Do not silently switch
        # away from a browser the user selected with --browser-executable.
        if not any(p.startswith("chromium-") and p[9:].isdigit() for p in chrome.parts):
            raise RuntimeError("Custom browser left untouched. Use the original --browser-executable to migrate.")
    core = current["developer_instructions"]
    if not isinstance(core, str) or digest(core.encode()) not in {
        "7a42fab511c85fa15d07677204f19b0ba922688d9a54d1785455b6433a8eac79",  # 244620e
        "74e77dea4dc96b5bcf6abea635150608bb5ff5eee18c48049fe01635c69216c2",  # 422fcb4
        "5b1b59caa9566dbb69028986a13777b2f458776bb12828de6a87dcc6088ff7c3",  # 1861699
        "531e8de7cb8fbe89acdfa533a8b781e969e438dec7ca99e20ba8a6a0c1fa2aaf",  # 16064fb
        digest((ROOT / "workflow/core.md").read_bytes()),
    }:
        raise ValueError
    template = profile_template()
    if b'developer_instructions = """\n' in previous:
        template = template.replace("@CORE@", '"""\n' + core + '"""')
    return render_profile(template, browser["command"], browser["args"][0], browser["args"][-1], core, root).encode()


def updated_profile(previous, state, rendered=None, *, legacy=False):
    """Verify ownership and managed settings, optionally refreshing generated lines."""
    conflict = RuntimeError("Codex profile is foreign or locally edited. Check workstyle.config.toml")
    if legacy:
        conflict = RuntimeError("Cannot verify unregistered workstyle.config.toml. "
                                "Existing profile left untouched. No settings were replaced.")
    if not isinstance(state, dict) or (not legacy and state.get("root") != str(ROOT)):
        raise conflict
    expected = state.get("profile_sha256")
    if digest(previous) == expected:
        return previous if rendered is None else rendered

    try:
        current = parse_toml(previous)
        browser = current["mcp_servers"]["workstyle_browser"]
        if legacy:
            normalized = previous.replace(b"\r\n", b"\n")
            original = legacy_original(current, normalized, rendered)
            if original == normalized:
                return previous if rendered is None else rendered
        else:
            # Registered older installations stored only the hash.
            template = state.get("profile_template", profile_template())
            if not isinstance(template, str):
                raise conflict
            original = render_profile(template, browser["command"], browser["args"][0], browser["args"][-1],
                                      current["developer_instructions"]).encode()
            if digest(original) != expected:
                raise conflict
        defaults = parse_toml(original)
        projects = current.get("projects", {})
        if (current == defaults or not isinstance(current.get("model_reasoning_effort"), str)
                or not isinstance(current.get("model", ""), str)
                or not isinstance(current.get("tui", {}), dict)
                or not isinstance(projects, dict)
                or any(not isinstance(entry, dict) or set(entry) != {"trust_level"}
                       or not isinstance(entry["trust_level"], str) for entry in projects.values())):
            raise conflict
        preferences = {key: current[key] for key in ("model", "model_reasoning_effort", "tui", "projects")
                       if key in current}

        # TOML booleans and integers must remain distinct (False == 0 in Python).
        def matches(actual, generated):
            wanted = {**generated, **preferences}
            return json.dumps(actual, sort_keys=True) == json.dumps(wanted, sort_keys=True)

        if not matches(current, defaults):
            raise conflict
        if rendered is None or original == rendered:
            return previous
        result = refresh_generated_lines(previous, original, rendered)
        if not matches(parse_toml(result), parse_toml(rendered)):
            raise conflict
        return result
    except (KeyError, IndexError, TypeError, ValueError):
        raise conflict from None


def links_for(codex_home, bin_dir):
    return {**{codex_home / "skills" / name: source for name, source in SKILLS.items()},
            bin_dir / "codex-work": ROOT / "bin/codex-work"}


def legacy_skill_target(name, target):
    """Recognize the exact relative layout under known Workstyle checkout names."""
    if name not in SKILLS or not isinstance(target, str) or "\0" in target:
        return False
    path = Path(target).parts
    suffix = SKILLS[name].relative_to(ROOT).parts
    return (len(path) > len(suffix) and path[-len(suffix):] == suffix
            and path[-len(suffix) - 1] in {"workstyle", "llm-work", "llm-work-src"})


def missing_skill(destination):
    try:
        (destination / "SKILL.md").lstat()
    except FileNotFoundError:
        return True
    # Inaccessible paths, non-directories and symlink loops are not evidence of removal.
    except OSError:
        pass
    return False


def current_link(destination, source):
    try:
        return destination.is_symlink() and destination.resolve(strict=True) == source.resolve()
    except (OSError, RuntimeError):  # Includes symlink loops on Python 3.10.
        return False


def check_links(codex_home, bin_dir, state, *, uninstall=False):
    """Preflight all destinations before preparing dependencies or changing links."""
    originals = state.get("previous_skill_links", {})
    if (not isinstance(originals, dict) or (originals and state.get("root") != str(ROOT))
            or any(not legacy_skill_target(name, target) for name, target in originals.items())):
        raise RuntimeError("Invalid skill link history in " + str(codex_home / "workstyle-install.json"))
    repairs = {}
    conflicts = []
    for destination, source in links_for(codex_home, bin_dir).items():
        if destination.name in originals:
            if destination.parent.is_symlink():
                raise RuntimeError("Skill directory changed. Left untouched: " + str(destination.parent))
            if not os.path.lexists(destination):
                continue
            target = os.readlink(destination) if destination.is_symlink() else None
            # A previous uninstall may have restored this link before a later step failed.
            if uninstall and target == originals[destination.name]:
                continue
            if target != str(source):
                raise RuntimeError("Previously repaired skill changed. Left untouched: " + str(destination))
            continue
        if uninstall or not os.path.lexists(destination) or current_link(destination, source):
            continue
        if destination.is_symlink():
            target = os.readlink(destination)
            if (not destination.parent.is_symlink() and legacy_skill_target(destination.name, target)
                    and missing_skill(destination)):
                repairs[destination.name] = target
                continue
            conflicts.append(f"{destination} -> {target}")
        else:
            conflicts.append(str(destination))
    if conflicts:
        raise RuntimeError("Existing destination left untouched: " + "\n".join(conflicts))
    if repairs and (codex_home / "workstyle-install.json").exists() and state.get("root") != str(ROOT):
        raise RuntimeError("Unrecognized installation state left untouched in " + str(codex_home))
    return repairs


def replace_link(destination, expected, target):
    """Keep the old link in place until its replacement is ready."""
    temporary = destination.with_name(destination.name + ".workstyle-" + secrets.token_hex(4))
    temporary.symlink_to(target, target_is_directory=True)
    try:
        if destination.parent.is_symlink() or os.readlink(destination) != expected:
            raise RuntimeError("Skill link changed during installation: " + str(destination))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def remove_created_link(destination, source):
    if destination.is_symlink() and os.readlink(destination) == str(source):
        destination.unlink()


def restore_profile(profile, candidate, previous):
    if profile.is_symlink() or not profile.is_file() or profile.read_bytes() != candidate:
        return
    if previous is None:
        profile.unlink()
    else:
        atomic_write(profile, previous)


def legacy_backup(home, record):
    """Return only a verified, private, local copy of the displaced profile."""
    name = record.get("directory") if isinstance(record, dict) else None
    if not isinstance(name, str) or not name.startswith("workstyle-") or Path(name).name != name:
        raise RuntimeError("Invalid legacy profile backup record")
    path = home / "backups" / name / "workstyle.config.toml"
    if any(item.is_symlink() for item in (path.parent.parent, path.parent, path)) or not path.is_file():
        raise RuntimeError("Missing or linked legacy profile backup: " + str(path))
    data = path.read_bytes()
    if digest(data) != record.get("sha256"):
        raise RuntimeError("Legacy profile backup changed: " + str(path))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path,
                        default=Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))))
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin")
    parser.add_argument("--browser-executable", type=Path, help="use an existing Chrome/Chromium executable")
    parser.add_argument("--update", action="store_true", help="refresh managed settings and keep Codex preferences")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    codex_home = args.codex_home.expanduser().resolve()
    bin_dir = args.bin_dir.expanduser().resolve()
    links = links_for(codex_home, bin_dir)
    profile = codex_home / "workstyle.config.toml"
    state_path = codex_home / "workstyle-install.json"
    state = load_json(state_path)
    repairs = check_links(codex_home, bin_dir, state, uninstall=args.uninstall)
    originals = state.get("previous_skill_links", {})
    legacy_record = state.get("legacy_profile")
    if legacy_record is not None and (not isinstance(legacy_record, dict) or state.get("root") != str(ROOT)):
        raise RuntimeError("Invalid legacy profile record: " + str(state_path))
    if os.path.lexists(profile) and (profile.is_symlink() or not profile.is_file()):
        raise RuntimeError("Existing profile left untouched: " + str(profile))
    if args.uninstall:
        saved = legacy_backup(codex_home, legacy_record) if legacy_record is not None else None
        expected = (legacy_record.get("installed_sha256") if saved is not None else state.get("profile_sha256"))
        if profile.exists() and (state.get("root") != str(ROOT) or
                                 expected != digest(profile.read_bytes())):
            raise RuntimeError("Profile is untracked or locally edited; uninstall refused: " + str(profile))
        if saved is not None:
            restore_baseline(codex_home, saved, atomic_write)
        for destination, source in links.items():
            if destination.name in originals:
                original = originals[destination.name]
                if destination.is_symlink() and os.readlink(destination) != original:
                    replace_link(destination, str(source), original)
                    print("Restored", destination)
            elif current_link(destination, source):
                destination.unlink()
                print("Removed", destination)
        if saved is not None:
            atomic_write(profile, saved)
            print("Restored", profile)
        elif profile.is_file():
            profile.unlink()
            print("Removed", profile)
        if state_path.exists() and state.get("root") == str(ROOT):
            state_path.unlink()
        return 0
    template = profile_template()
    rendered = profile_text(args.browser_executable, template).encode("utf-8")
    for name, source in SKILLS.items():
        if not (source / "SKILL.md").is_file():
            raise RuntimeError("Missing skill: " + name)
    previous = profile.read_bytes() if profile.exists() else None
    candidate = rendered
    adopting = previous is not None and previous != rendered and not state_path.exists()
    if previous is not None and previous != rendered:
        if not adopting and not args.update and state.get("profile_sha256") != digest(rendered):
            raise RuntimeError("Existing profile left untouched. Check before using --update: " + str(profile))
        candidate = updated_profile(previous, state, rendered, legacy=adopting)
    backup_profile = adopting or (previous is not None and previous != candidate)
    if backup_profile or repairs:
        backups = codex_home / "backups"
        if backups.is_symlink():
            raise RuntimeError("Backup directory must not be a symlink: " + str(backups))
        backups.mkdir(mode=0o700, exist_ok=True)
        backup = backups / ("workstyle-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3))
        backup.mkdir(mode=0o700)
        if backup_profile:
            atomic_write(backup / profile.name, previous)
            print("Profile backup:", backup)
            if adopting:
                legacy_record = {"directory": backup.name, "sha256": digest(previous),
                                 "installed_sha256": digest(candidate)}
                print("Migrating verified legacy Workstyle profile:", profile)
        if repairs:
            atomic_write(backup / "skill-links.json", (json.dumps(repairs, indent=2) + "\n").encode())
            print("Skill link backup:", backup / "skill-links.json")
    # The pristine hash excludes personal preferences. Preserve original link text across updates.
    metadata = {"root": str(ROOT), "profile_sha256": digest(rendered), "profile_template": template}
    if originals or repairs:
        metadata["previous_skill_links"] = {**originals, **repairs}
    if legacy_record is not None:
        if previous is not None and legacy_record.get("installed_sha256") == digest(previous):
            legacy_record["installed_sha256"] = digest(candidate)
        metadata["legacy_profile"] = legacy_record
    with ExitStack() as rollback:
        for destination, source in links.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.name in repairs:
                old = repairs[destination.name]
                if not missing_skill(destination):
                    raise RuntimeError("Skill changed during installation: " + str(destination))
                replace_link(destination, old, source)
                rollback.callback(replace_link, destination, str(source), old)
                print("Repaired", destination)
            elif not os.path.lexists(destination):
                destination.symlink_to(source, target_is_directory=source.is_dir())
                rollback.callback(remove_created_link, destination, source)
            elif not current_link(destination, source):
                raise RuntimeError("Destination changed during installation: " + str(destination))
            if destination.name not in repairs:
                print("Linked", destination)
        if previous != candidate:
            if profile.is_symlink() or (profile.read_bytes() if profile.exists() else None) != previous:
                raise RuntimeError("Codex profile changed during installation. Retry after checking " + str(profile))
            atomic_write(profile, candidate)
            rollback.callback(restore_profile, profile, candidate, previous)
        atomic_write(state_path, (json.dumps(metadata, indent=2) + "\n").encode())
        rollback.pop_all()
    print("Codex profile ready. The bootstrap installer provides the llm-work command.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        print("Install failed:", error, file=sys.stderr)
        raise SystemExit(1)
