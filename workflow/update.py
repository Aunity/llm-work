"""Query the launcher checkout and refresh only its registered installations."""
import json
import os
from pathlib import Path
import subprocess
import sys

from harnesses import HARNESSES, ROOT, WORKSTYLE_VERSION, load_json
from install import digest


def git(*args, timeout=None):
    # A shell in another repository (including a Git hook) can export its index.
    local = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_NAMESPACE"}
    env = {key: value for key, value in os.environ.items() if key not in local}
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--git-dir=.git", "--work-tree=.", *args],
        cwd=ROOT, env=env, text=True, stderr=subprocess.PIPE, timeout=timeout).strip()


def launcher_version():
    if not (ROOT / ".git").exists():
        return WORKSTYLE_VERSION
    try:
        revision = git("describe", "--always", "--exclude=*", "--dirty", "--abbrev=7", timeout=2)
    except (OSError, subprocess.SubprocessError):
        return WORKSTYLE_VERSION
    return f"{WORKSTYLE_VERSION} ({revision})"


def source_branch():
    if not (ROOT / ".git").exists():
        raise RuntimeError("No Git checkout at " + str(ROOT) + ". Use --no-pull to apply the local source.")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise RuntimeError("Launcher checkout has local changes. Keep them safe or explicitly use --no-pull.")
    try:
        branch = git("symbolic-ref", "--quiet", "HEAD")
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Detached HEAD. Select a tracking branch or keep this revision with --no-pull.") from error
    upstream = git("for-each-ref", "--format=%(upstream:remotename)%09%(upstream:remoteref)", branch)
    remote, _, ref = upstream.partition("\t")
    if not remote or remote == "." or not ref.startswith("refs/heads/"):
        raise RuntimeError("No remote upstream for " + branch + ". Configure one or use --no-pull.")
    return branch, remote, ref


def fast_forward(branch, remote, ref):
    # Fetch the configured branch explicitly so a deleted upstream cannot silently
    # fall back to a stale remote-tracking ref. Never reset, stash or change branch.
    previous = git("rev-parse", "HEAD")
    print(f"Updating {ROOT} from {remote} {ref} (previous {previous[:12]})", flush=True)
    git("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--", remote, ref)
    # FETCH_HEAD is shared with other fetches, e.g. those initiated by an editor.
    target = git("rev-parse", "--verify", "@{upstream}^{commit}")
    if source_branch() != (branch, remote, ref) or git("rev-parse", "HEAD") != previous:
        raise RuntimeError("Launcher branch changed during fetch. Review the checkout and retry.")
    if previous == target:
        return
    try:
        git("merge-base", "--is-ancestor", previous, target)
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Cannot fast-forward. Review local and upstream commits before retrying.") from error
    git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", target)


def check_baseline(directory):
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib

    prior = load_json(directory / "baseline-install.json")
    agents, config = directory / "AGENTS.md", directory / "config.toml"
    message = "Codex baseline is missing or locally edited. Check " + str(directory)
    if (any(p.is_symlink() or not p.is_file() for p in (agents, config))
            or digest(agents.read_bytes()) != prior.get("agents_sha256")):
        raise RuntimeError(message)
    current = tomllib.loads(config.read_text(encoding="utf-8"))
    # Compare only previously managed values. Other providers and settings are private.
    for key, actual in (("settings", current), ("services", current.get("mcp_servers"))):
        expected = prior.get(key)
        if (not isinstance(actual, dict) or not isinstance(expected, dict) or not expected
                or any(actual.get(name) != value for name, value in expected.items())):
            raise RuntimeError(message)


def installation_command(home, harness):
    from adapter_install import verify_installation

    state = verify_installation(home, harness)
    bindir = Path(state["bin_dir"])
    link = bindir / "llm-work"
    if not bindir.is_absolute() or not link.is_symlink() or link.resolve() != ROOT / "bin/llm-work":
        raise RuntimeError("Expected the registered llm-work link at " + str(link))
    options = state.get("options")
    if (not isinstance(options, dict) or not isinstance(options.get("workflow_only"), bool)
            or "browser_executable" not in options or (harness == "codex" and not options.get("codex_home"))):
        raise RuntimeError(f"Missing install options for {harness}. In {ROOT} run python3 workflow/bootstrap.py "
                           f"--harness {harness} --update once with your original installation options.")
    command = [sys.executable, str(ROOT / "workflow/bootstrap.py"), "--update", "--harness", harness,
               "--workstyle-home", str(home), "--bin-dir", str(bindir)]
    if options["workflow_only"]:
        command.append("--workflow-only")
    browser = options["browser_executable"]
    if browser is not None:
        if (not isinstance(browser, str) or not Path(browser).is_absolute()
                or not Path(browser).is_file() or not os.access(browser, os.X_OK)):
            raise RuntimeError("Check the registered --browser-executable for " + harness)
        command.extend(["--browser-executable", browser])
    if harness == "codex":
        path = options["codex_home"]
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise RuntimeError("Invalid registered --codex-home")
        directory = Path(path)
        profile = directory / "workstyle.config.toml"
        owner = load_json(directory / "workstyle-install.json")
        if (owner.get("root") != str(ROOT) or profile.is_symlink() or not profile.is_file()
                or owner.get("profile_sha256") != digest(profile.read_bytes())):
            raise RuntimeError("Codex profile is missing, foreign or locally edited. Check " + str(profile))
        if not options["workflow_only"]:
            check_baseline(directory)
        command.extend(["--codex-home", path])
    return command


def run_update(home, harness, no_pull, skip_deps, dry_run):
    from adapter_install import owned_state, safe_home

    try:
        safe_home(home)
        names = [harness] if harness else [name for name in HARNESSES if owned_state(home, name)]
        if not names:
            raise RuntimeError(f"No registered installations in {home}. Check WORKSTYLE_HOME or run "
                               "python3 workflow/bootstrap.py --harness NAME first.")
        commands = [installation_command(home, name) for name in names]
        # All adapters share npm packages. Prepare pinned Chromium first if any adapter needs it.
        commands.sort(key=lambda command: "--browser-executable" in command)
        for index, command in enumerate(commands):
            if skip_deps or index:
                command.append("--skip-deps")
        source = None if no_pull else source_branch()
        if dry_run:
            print(json.dumps({"cwd": str(ROOT), "fast_forward": source, "commands": commands}, ensure_ascii=False))
            return 0
        if source:
            fast_forward(*source)
        for command in commands:
            result = subprocess.run(command, cwd=ROOT)
            if result.returncode:
                print("Update incomplete. Completed stages are retained. Fix the error and retry with --no-pull.",
                      file=sys.stderr)
                return result.returncode
        # The fast-forward may have replaced both the launcher and its version constant.
        return subprocess.call([sys.executable, str(ROOT / "bin/llm-work"), "version"], cwd=ROOT)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else error
        print("Update stopped:", detail, file=sys.stderr)
        return 1
