#!/usr/bin/env python3
"""Prepare pinned browser dependencies, install Workstyle, and check the result."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from adapter_install import register_adapter
from adapter_migration import plan_migration
from harnesses import HARNESSES, executable, load_json, workstyle_home
from install import atomic_write, check_links, legacy_backup
from legacy import adopt_baseline

ROOT = Path(__file__).resolve().parent.parent
BROWSER = ROOT / "workflow/browser"


def run(command, cwd=ROOT):
    print("Running:", " ".join(map(str, command)), flush=True)
    subprocess.run([str(part) for part in command], cwd=cwd, check=True)


def prerequisites(harnesses):
    if sys.version_info < (3, 10):
        raise RuntimeError("Python 3.10 or newer is required")
    if sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None:
        raise RuntimeError("Python 3.10 needs tomli; install requirements.txt in your Python environment")
    for name in ("node", "npm"):
        if not shutil.which(name):
            raise RuntimeError(name + " is missing from PATH; see QUICKSTART.md")
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    if int(node.lstrip("v").split(".")[0]) < 20:
        raise RuntimeError("Pinned Playwright requires Node >=20; found " + node)
    versions = []
    for harness in harnesses:
        binary = executable(harness, probe=harness != "codex")
        version = subprocess.check_output([binary, "--version"], text=True, timeout=20).strip()
        if harness == "codex":
            match = re.search(r"(\d+)\.(\d+)\.(\d+)", version)
            if not match or tuple(map(int, match.groups())) < (0, 134, 0):
                raise RuntimeError("Separate profile files require Codex >=0.134.0; found " + version)
        versions.append(harness + " " + version)
    print("Runtime:", sys.version.split()[0], node, *versions, flush=True)


def check_packages():
    locked = json.loads((BROWSER / "package-lock.json").read_text())["packages"]
    for name, package in locked.items():
        if not name or package.get("optional"):
            continue
        installed = BROWSER / name / "package.json"
        if not installed.is_file() or json.loads(installed.read_text())["version"] != package["version"]:
            raise RuntimeError("Missing or mismatched " + name + "; rerun without --skip-deps")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", choices=[*HARNESSES, "all"], default="codex",
                        help="CLI to install (default: codex); all requires all three CLIs")
    parser.add_argument("--workstyle-home", type=Path, default=workstyle_home())
    parser.add_argument("--codex-home", type=Path,
                        default=Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))))
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin")
    parser.add_argument("--workflow-only", action="store_true", help="leave ordinary Codex configuration untouched")
    parser.add_argument("--replace-legacy-browser", action="store_true",
                        help="back up config.toml and reset only a conflicting workstyle_browser during legacy migration")
    parser.add_argument("--migrate-adapters", action="store_true",
                        help="transfer verified registrations even if the previous checkout still exists or bin-dir changed")
    parser.add_argument("--skip-deps", action="store_true", help="use already prepared pinned npm packages and browser")
    parser.add_argument("--browser-executable", type=Path, help="use existing Chrome/Chromium instead of downloading it")
    parser.add_argument("--with-system-deps", action="store_true", help="allow Playwright to install OS libraries (may need sudo)")
    parser.add_argument("--update", action="store_true", help="refresh managed files and preserve Codex preferences")
    parser.add_argument("--mcp", action="store_true", help="also exercise external MCPs and browser interaction")
    args = parser.parse_args()
    if args.skip_deps and args.with_system_deps:
        parser.error("--skip-deps and --with-system-deps cannot be combined")
    if args.browser_executable and args.with_system_deps:
        parser.error("install OS libraries for a custom browser separately")
    harnesses = list(HARNESSES) if args.harness == "all" else [args.harness]
    if args.replace_legacy_browser and (args.workflow_only or "codex" not in harnesses):
        parser.error("--replace-legacy-browser requires a full Codex installation")
    prerequisites(harnesses)
    home, bindir = args.codex_home.expanduser().resolve(), args.bin_dir.expanduser().resolve()
    work_home = args.workstyle_home.expanduser().absolute()
    migration = plan_migration(work_home, harnesses, bindir, explicit=args.migrate_adapters)
    if "codex" in harnesses:
        check_links(home, bindir, load_json(home / "workstyle-install.json"))
    if not args.skip_deps:
        run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=BROWSER)
    check_packages()
    if not args.skip_deps and not args.browser_executable:
        command = ["node", BROWSER / "node_modules/playwright/cli.js", "install", "chromium", "--no-shell"]
        if args.with_system_deps:
            command.append("--with-deps")
        run(command, cwd=BROWSER)
    common = ["--codex-home", home]
    update = ["--update"] if args.update else []
    browser = ["--browser-executable", args.browser_executable.expanduser().resolve()] if args.browser_executable else []
    for harness in harnesses:
        if harness == "codex":
            run([sys.executable, ROOT / "workflow/install.py", *common, "--bin-dir", bindir, *update, *browser])
            if not args.workflow_only:
                record = load_json(home / "workstyle-install.json").get("legacy_profile")
                previous = legacy_backup(home, record) if record else None
                with adopt_baseline(home, previous, atomic_write,
                                    replace_browser=args.replace_legacy_browser) as adopting:
                    baseline_update = ["--update"] if adopting else update
                    run([sys.executable, ROOT / "baseline/apply.py", *common, *baseline_update])
            run([sys.executable, ROOT / "workflow/check.py", *common, *(["--mcp"] if args.mcp else []),
                 *([] if args.workflow_only else ["--skip-context7"])])
            if not args.workflow_only:
                run([sys.executable, ROOT / "baseline/check.py", *common, *(["--mcp"] if args.mcp else [])])
        print("Registering adapter:", harness, flush=True)
        register_adapter(work_home, harness, bindir, browser=args.browser_executable, workflow_only=args.workflow_only,
                         codex_home=home, update=args.update, migration=migration)
        if harness != "codex":
            run([sys.executable, ROOT / "workflow/adapter_install.py", "--harness", harness,
                 "--workstyle-home", work_home, "--check", *(["--mcp"] if args.mcp else [])])
    print("Installed and checked. Add", bindir, "to PATH, then run llm-work in your project directory.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print("Bootstrap stopped:", error, file=sys.stderr)
        print("Completed stages are retained; resolve the error and rerun. See QUICKSTART.md for rollback.", file=sys.stderr)
        raise SystemExit(1)
