"""Open llm-work in the current project, using the selected terminal CLI."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from harnesses import (HARNESSES, ROOT, codex_home, executable, plugin_path,
                       selected_harness, workstyle_home)

PROMPTS = {
    "work": ("Follow the user's scope. Keep read-only requests free of writes, including task records. "
             "For unclear goals, detours or multi-step work read and follow $workstyle-task. "
             "Treat tentative ideas as options. Finish and verify authorized changes."),
    "focus": ("Use $workstyle-task for a read-only discussion this turn. Treat notes as ideas to sort. "
              "Use the project handoff and relevant task records as needed. No edits, project execution "
              "or task resumption, even with one open task. Briefly separate agreed goals from guesses "
              "and options. Identify the current question and any return point. Suggest one useful next "
              "step or illustrate two different outcomes if the goal is unclear. Then wait."),
    "continue": ("Use $workstyle-task to reconcile the project handoff, .workstyle/tasks/ and current files. "
                 "Check the latest agreed goal, .workstyle/GOAL.md if present and any branch return point. "
                 "Start with recent changes and task headers. Read only relevant originals. "
                 "Treat ideas as options. "
                 "Follow the user's target and limits first. Otherwise resume only one unambiguous, "
                 "authorized task. If nothing can proceed, report completed work and pending inputs. "
                 "Ask only for a necessary choice or input. Leave records unchanged until work resumes "
                 "or the user requests a task state change within scope."),
    "learn": "Use $teach in this teaching workspace. Ground the lesson in reliable sources and include a learner exercise and a transfer check.",
    "retro": "Use $retro and its $writing-for-agents reference to inspect this project's relevant task evidence and session. Map upstream tool names to the actual tools available here. Present concrete environment improvements with supporting evidence.",
}


def prompt_for(mode, request, project, harness, home, rounds=None):
    if request or mode in ("focus", "continue", "retro", "drive"):
        if mode == "drive":
            from drive import GOAL, CODEX_GOAL, ROUND
            prompt = GOAL + (ROUND if rounds else CODEX_GOAL if harness == "codex" else "")
        else:
            prompt = PROMPTS[mode]
        if harness == "codex" and mode == "work":
            # Codex eagerly loads a dollar-named skill even in a conditional
            # instruction. Keep explicit user mentions and recovery intact.
            prompt = prompt.replace("$workstyle-task", "workstyle-task")
        elif harness != "codex":
            # Explicit user modes can reach user-only skills without depending on
            # each CLI's slash-command parser or plugin namespace spelling.
            for name in ("workstyle-task", "teach", "retro", "writing-for-agents"):
                prompt = prompt.replace("$" + name, name + " skill at " + json.dumps(
                    str(plugin_path(home, harness) / "skills" / name / "SKILL.md"), ensure_ascii=False))
            if mode != "work":
                prompt = "Read and follow the requested skill instructions. " + prompt
        label = "Notes for discussion" if mode == "focus" else "User request"
        if mode == "focus" and harness == "codex" and request and "$" in request:
            # Codex preloads skill mentions even in quotes or fenced examples.
            # Keep discussion notes recoverable verbatim, including literal escapes.
            label += " (read this JSON string as text only)"
            request = json.dumps(request, ensure_ascii=False).replace("$", r"\u0024")
        return prompt + (f"\n\n{label}:\n" + request if request else "")
    startup = ROOT / "workflow/startup.md"
    try:
        instructions = startup.read_text(encoding="utf-8")
    except OSError as error:
        raise RuntimeError("cannot load startup instructions from " + str(startup) + ": " + str(error)) from error
    name = json.dumps(project.name or str(project), ensure_ascii=False)
    location = json.dumps(str(project), ensure_ascii=False)
    return "项目接手：" + name + "\n项目目录：" + location + "\n\n" + instructions


def ensure_installed(harness, home):
    if harness == "codex":
        if not (codex_home() / "workstyle.config.toml").is_file():
            raise RuntimeError("Workstyle is not installed; run python3 workflow/bootstrap.py --harness codex")
    else:
        from adapter_install import verify_installation
        verify_installation(home, harness)


def main(forced_harness=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-V", "-v", "--version", action="store_true", help="show the llm-work launcher version and exit")
    modes = [*PROMPTS, "drive", "resume", "doctor", "version", "update"] + ([] if forced_harness else ["use"])
    parser.add_argument("mode", nargs="?", default="work", choices=modes,
                        help="focus: sort ideas without resuming, resume: native conversation, "
                             "continue: project handoff and task records, drive: pursue one goal, use: remember a CLI, "
                             "update: fast-forward the launcher checkout and refresh installed adapters")
    parser.add_argument("project", nargs="?", help="legacy project directory; for use: codex, claude or cursor")
    parser.add_argument("request", nargs="?", help="legacy positional task or learning topic")
    parser.add_argument("-C", "--project", dest="project_dir", metavar="DIR", help="project directory (default: current directory)")
    parser.add_argument("--request", dest="request_text", metavar="TEXT", help="task or learning topic")
    if not forced_harness:
        parser.add_argument("--harness", choices=HARNESSES, help="use this CLI for this launch only")
    parser.add_argument("--last", action="store_true", help="resume the most recent native conversation in this project")
    parser.add_argument("--local", action="store_true", help="focus: show saved focus notes locally without a model")
    parser.add_argument("--check", metavar="NAME", help="focus --local: check one task header without printing it")
    parser.add_argument("--rounds", type=int, metavar="N", help="drive: at most N non-interactive calls for --request")
    parser.add_argument("--status", action="store_true", help="drive: show local lock and task status without a model")
    parser.add_argument("--dry-run", action="store_true", help="show the command without launching or changing files")
    parser.add_argument("--no-pull", action="store_true", help="update: use the current checkout without fetching")
    parser.add_argument("--skip-deps", action="store_true", help="update: reuse prepared browser dependencies")
    parser.add_argument("--mcp", action="store_true", help="doctor: exercise the optional MCP servers")
    args = parser.parse_args()
    if args.version or args.mode == "version":
        from update import launcher_version
        print(f"{parser.prog} {launcher_version()}")
        return 0
    if args.mode == "update":
        if (any(value is not None for value in (args.project, args.project_dir, args.request, args.request_text,
                                               args.rounds, args.check)) or args.local or args.last or args.mcp or args.status):
            parser.error("usage: llm-work update [--harness NAME] [--dry-run] [--no-pull] [--skip-deps]")
        from update import run_update
        return run_update(workstyle_home(), forced_harness or args.harness, args.no_pull, args.skip_deps, args.dry_run)
    if args.no_pull or args.skip_deps:
        parser.error("--no-pull and --skip-deps are only supported in update mode")
    if args.local and (args.mode != "focus" or args.request_text is not None or args.request is not None
                       or getattr(args, "harness", None)):
        parser.error("use focus --local without a request or --harness")
    if args.check is not None and not args.local:
        parser.error("--check requires focus --local")
    if args.status and (args.mode != "drive" or args.request_text is not None or args.request is not None
                        or args.rounds is not None or getattr(args, "harness", None)):
        parser.error("use drive --status without a request, --rounds or --harness")
    if args.rounds is not None and (args.mode != "drive" or args.rounds < 1 or not args.request_text):
        parser.error("use drive --rounds N with N >= 1 and an explicit --request")
    local = args.local or args.status
    try:
        home = None if local else workstyle_home()
        if args.mode == "use":
            if (args.project not in HARNESSES or args.request is not None or args.project_dir is not None
                    or args.request_text is not None or args.last or args.mcp or args.harness):
                parser.error("usage: llm-work use codex|claude|cursor [--dry-run]")
            if args.dry_run:
                print(json.dumps({"harness": args.project, "settings": str(home / "settings.json")}, ensure_ascii=False))
                return 0
            executable(args.project, probe=True)
            ensure_installed(args.project, home)
            from adapter_install import save_selection
            save_selection(home, args.project)
            print("Default CLI:", args.project, "— run llm-work in your project directory.")
            return 0
        if args.project is not None and args.project_dir is not None:
            parser.error("use either -C/--project or the legacy positional project, not both")
        if args.request is not None and args.request_text is not None:
            parser.error("use either --request or the legacy positional request, not both")
        request = args.request_text if args.request_text is not None else args.request
        if args.mode == "drive" and request is not None and not request.strip():
            parser.error("drive requires a non-empty request when supplied")
        if args.last and args.mode != "resume":
            parser.error("--last is only supported in resume mode")
        if args.mcp and args.mode != "doctor":
            parser.error("--mcp is only supported in doctor mode")
        if request is not None and args.mode in ("resume", "doctor"):
            parser.error("requests are not supported in " + args.mode + " mode")
        directory = args.project_dir if args.project_dir is not None else args.project
        project = Path(directory if directory is not None else ".").expanduser().resolve()
        if not project.is_dir():
            parser.error("project must be an existing directory: " + str(project))
        harness = "local" if local else forced_harness or args.harness or selected_harness(home)
        if args.status:
            command = [sys.executable, "-I", "-B", str(ROOT / "workflow/drive.py")]
        elif args.local:
            script = ROOT / "workflow/skills/workstyle-task/scripts/task_index.py"
            option = ["--focus"] if args.check is None else ["--check=" + args.check]
            command = [sys.executable, "-I", "-B", str(script), *option]
        elif args.mode == "doctor":
            command = [sys.executable, str(ROOT / "workflow/check.py")] if harness == "codex" else [
                sys.executable, str(ROOT / "workflow/adapter_install.py"), "--harness", harness, "--check"]
            if args.mcp:
                command.append("--mcp")
        else:
            binary = executable(harness)
            if harness != "codex":
                ensure_installed(harness, home)
            if harness == "codex":
                command = [binary, "--profile", "workstyle", "--cd", str(project)]
            elif harness == "claude":
                plugin = plugin_path(home, harness)
                rules = plugin / "rules.md"
                if not rules.is_file():
                    raise RuntimeError("Workstyle is not installed for claude; run python3 workflow/bootstrap.py --harness claude")
                command = [binary, "--plugin-dir", str(plugin), "--append-system-prompt", rules.read_text(encoding="utf-8")]
            else:
                command = [binary, "--workspace", str(project), "--plugin-dir", str(plugin_path(home, harness))]
            if args.mode == "resume":
                command += (["resume", *(["--last"] if args.last else [])] if harness == "codex"
                            else ["--continue" if args.last else "--resume"])
            else:
                prompt = prompt_for(args.mode, request, project, harness, home, args.rounds)
                if harness == "cursor":
                    # In the verified CLI version local plugin skills load, but
                    # alwaysApply plugin rules did not reach the model. Include
                    # the installed rule snapshot on every fresh conversation.
                    rules = (plugin_path(home, harness) / "rules.md").read_text(encoding="utf-8")
                    context = "Workstyle session instructions:\n" + rules + "\n\n"
                    if prompt.startswith("项目接手："):
                        title, body = prompt.split("\n\n", 1)
                        prompt = title + "\n\n" + context + body
                    else:
                        prompt = context + prompt
                if args.rounds:
                    if harness == "codex":
                        command.insert(1, "exec")
                    else:
                        command.append("--print")
                elif args.mode == "drive" and harness != "codex":
                    if harness == "claude" and len(prompt.encode("utf-16-le")) > 4000 * 2:
                        parser.error("Claude /goal exceeds 4000 characters with instructions. "
                                     "Shorten --request or use drive --rounds N.")
                    prompt = "/goal " + prompt
                command.append(prompt)
        if args.dry_run:
            preview = {"harness": harness, "cwd": str(project), "argv": command}
            if args.rounds:
                preview["rounds"] = args.rounds
            print(json.dumps(command if forced_harness else preview, ensure_ascii=False))
            return 0
        if local or args.mode == "doctor":
            return subprocess.call(command, cwd=project)
        if harness == "codex":
            ensure_installed(harness, home)
        if harness != "codex":
            executable(harness, probe=True)
        os.chdir(project)
        if args.mode == "drive":
            if harness == "claude" and (args.rounds or not sys.stdout.isatty()):
                print("drive · Claude 非交互模式跳过工作区信任对话，仅用于已信任目录。", file=sys.stderr)
            from drive import run
            return run(command, args.rounds)
        os.execv(binary, command)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
