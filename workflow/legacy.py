"""Bridge the original unregistered Codex baseline to the normal update and restore paths."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path

from harnesses import ROOT, load_json

# The original baseline/AGENTS.md from 244620e, before the multi-CLI wording change.
OLD_AGENTS = "67afc426168c54c10541e8e6c69312e58b3beac0ebf0fbe27bf30085f8e1e7e5"


def parse_toml(data):
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    return tomllib.loads(data.decode())


def previous_root(browser):
    cli = Path(browser["args"][0])
    suffix = Path("workflow/browser/node_modules/@playwright/mcp/cli.js")
    if not cli.is_absolute() or ".." in cli.parts or not cli.match(str(suffix)):
        raise ValueError("Unrecognized legacy browser path")
    return cli.parents[len(suffix.parts) - 1]


def registered_browser(data):
    state = json.loads(data)
    services = state.get("services") if isinstance(state, dict) else None
    return services.get("workstyle_browser") if isinstance(services, dict) else None


def old_links(home, browser, saved=None):
    """Only accept the nine baseline names under the same old root as the verified profile."""
    skills = home / "skills"
    root = previous_root(browser)
    sources = load_json(ROOT / "baseline/sources.json")["skills"]
    found = {}
    for item in sources:
        name = item["name"]
        link = skills / name
        if saved is None:
            if not link.is_symlink() or skills.is_symlink():
                continue
            target = os.readlink(link)
            try:
                (link / "SKILL.md").lstat()
            except FileNotFoundError:
                pass
            else:
                continue
        elif name in saved:
            target = saved[name]
        else:
            continue
        expected = root / "baseline/skills" / name
        if isinstance(target, str) and Path(os.path.abspath(skills / target)) == expected:
            found[name] = target
    return found


def put_back(link, target, *, rollback=False):
    if link.parent.is_symlink():
        raise RuntimeError("Skill directory changed: " + str(link.parent))
    if rollback and link.is_symlink() and os.readlink(link) == str(ROOT / "baseline/skills" / link.name):
        link.unlink()
    if not os.path.lexists(link):
        link.symlink_to(target, target_is_directory=True)


def restore_state(path, original, expected, write):
    if path.is_symlink() or not path.is_file() or path.read_bytes() != expected:
        raise RuntimeError("Baseline registration changed: " + str(path))
    if original is None:
        path.unlink()
    else:
        write(path, original)


def rollback_files(home, earlier, registration, originals, write):
    """Undo writes from this failed apply only if the recorded output is still intact."""
    for backup in set((home / "backups").glob("cli-baseline-*")) - earlier:
        record = backup / "baseline-install.json"
        if (backup.is_symlink() or record.is_symlink() or not record.is_file()
                or record.read_bytes() != registration):
            continue
        manifest = load_json(backup / "manifest.json")
        if manifest.get("codex_home") != str(home):
            continue
        for name, field in (("config.toml", "after_config_sha256"), ("AGENTS.md", "after_agents_sha256")):
            path = home / name
            if path.is_symlink() or not path.is_file():
                continue
            current = path.read_bytes()
            if current == originals[name] or hashlib.sha256(current).hexdigest() != manifest.get(field):
                continue
            if originals[name] is None:
                path.unlink()
            else:
                write(path, originals[name])
        return


@contextmanager
def adopt_baseline(home, profile, write):
    """Let baseline/apply.py perform its usual backed-up update against verified old values."""
    state_path = home / "baseline-install.json"
    if profile is None or state_path.is_symlink() or (state_path.exists() and not state_path.is_file()):
        yield False
        return
    browser = parse_toml(profile)["mcp_servers"]["workstyle_browser"]
    prior = state_path.read_bytes() if state_path.is_file() else None
    if prior is not None and registered_browser(prior) != browser:
        yield False
        return
    links = old_links(home, browser)
    config, agents = home / "config.toml", home / "AGENTS.md"
    if config.is_symlink() or agents.is_symlink():
        raise RuntimeError("Existing configuration/state symlink left untouched")
    originals = {p.name: p.read_bytes() if p.is_file() else None for p in (config, agents)}
    current = parse_toml(originals["config.toml"] or b"")
    existing = current.get("mcp_servers", {}).get("workstyle_browser")
    old_browser = json.dumps(existing, sort_keys=True) == json.dumps(browser, sort_keys=True)
    old_agents = hashlib.sha256(originals["AGENTS.md"] or b"").hexdigest() == OLD_AGENTS
    if prior is not None and (not old_browser or (not links and previous_root(browser) == ROOT)):
        yield False
        return
    if not (links or old_browser or old_agents):
        yield False
        return

    # The baseline installer includes this transitional record in its private backup.
    # An existing registration is kept verbatim so rollback preserves its bytes.
    adoption = {"legacy_profile_sha256": hashlib.sha256(profile).hexdigest(), "legacy_skill_links": links,
                "services": {"workstyle_browser": browser} if old_browser else {},
                "settings": {"web_search": "live", "plan_mode_reasoning_effort": "xhigh"} if old_browser else {},
                "agents_sha256": OLD_AGENTS if old_agents else None}
    if prior is not None:
        adoption["prior_registration"] = prior.decode()
    data = (json.dumps(adoption, indent=2) + "\n").encode()
    with ExitStack() as rollback:
        if state_path.is_symlink() or (state_path.read_bytes() if state_path.exists() else None) != prior:
            raise RuntimeError("Baseline registration changed during migration")
        write(state_path, data)
        rollback.callback(restore_state, state_path, prior, data, write)
        for name, target in links.items():
            link = home / "skills" / name
            if link.parent.is_symlink() or os.readlink(link) != target:
                raise RuntimeError("Old baseline skill changed: " + str(link))
            link.unlink()
            rollback.callback(put_back, link, target, rollback=True)
        earlier = set((home / "backups").glob("cli-baseline-*"))
        rollback.callback(rollback_files, home, earlier, data, originals, write)
        yield True
        rollback.pop_all()


def restore_baseline(home, profile, write):
    """Finish the legacy rollback only after baseline --restore put back its original record."""
    state_path = home / "baseline-install.json"
    if state_path.is_symlink() or not state_path.is_file():
        return
    data = state_path.read_bytes()
    state = json.loads(data)
    if not isinstance(state, dict) or state.get("legacy_profile_sha256") != hashlib.sha256(profile).hexdigest():
        return
    browser = parse_toml(profile)["mcp_servers"]["workstyle_browser"]
    prior = state.get("prior_registration")
    if prior is not None and (not isinstance(prior, str) or registered_browser(prior) != browser):
        raise RuntimeError("Invalid prior baseline registration")
    links = state.get("legacy_skill_links")
    skills = home / "skills"
    if (not isinstance(links, dict) or old_links(home, browser, links) != links
            or (links and skills.is_symlink())):
        raise RuntimeError("Invalid legacy baseline link history")
    for name, target in links.items():
        link = skills / name
        if os.path.lexists(link) and not (link.is_symlink() and os.readlink(link) == target):
            raise RuntimeError("Changed baseline skill left untouched: " + str(link))
    for name, target in links.items():
        put_back(skills / name, target)
    restore_state(state_path, prior.encode() if prior is not None else None, data, write)
