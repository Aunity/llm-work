# LLM Work 部署与使用

首次安装和直接调用 Python 脚本时进入本仓库根目录。安装后，在任意目录都能用 `llm-work version` 查看版本，用 `llm-work update` 更新安装。日常工作在各自项目文件夹进行。

当前源码版本为 `1.1.0-beta.2`。克隆仓库默认使用 `main`。从已发布的 `v1.1.0-beta.1` 升级时，请先按[旧版首次迁移](#旧版首次迁移或手动更新)登记安装选项。

## 前置条件

| 项目 | 要求 |
| --- | --- |
| 系统 | 优先支持 Linux / WSL2；macOS 使用 Playwright 的平台路径解析，但尚未实机验收；Windows 原生未支持 |
| Git | 克隆和跟随上游更新时使用。仅从本地源码安装或查询基础版本号时可省略 |
| Python | 3.10+；推荐 3.11+，自带 `tomllib` |
| Node.js / npm | Node 20+；本次使用 Node 22；锁定的 Playwright 要求 Node 20+ |
| 所选 CLI | Codex 0.134.0+；或支持本地插件的 Claude Code / Cursor Agent CLI，安装器检查所需接口 |
| 网络 | 首次部署需要 npm registry 和 Playwright 浏览器下载地址；HTTP MCP 另需访问对应服务 |

Python 3.10 需要 `tomli`。在自己的 Python 环境安装 `python3 -m pip install -r requirements.txt`；系统 Python 禁止安装时先建立并激活虚拟环境，后续安装与 `doctor` 使用该环境的 Python。Python 3.11+ 无额外 Python 依赖。

先安装并登录所用工具：[Codex CLI](https://learn.chatgpt.com/docs/cli)、[Claude Code](https://code.claude.com/docs/en/setup)、[Cursor Agent CLI](https://cursor.com/docs/cli/installation)。模型、provider 与账户权限由每台机器单独配置。适配接口、已核对版本和差异见 [CLI 接入说明](workflow/HARNESSES.md)。

## 首次部署

把源码放在长期保留的独立目录。下方路径可替换，程序将从安装时的路径生成链接。已有安装沿用原目录。

```bash
git clone https://github.com/Aunity/llm-work.git "$HOME/.local/share/llm-work-src"
cd "$HOME/.local/share/llm-work-src"
python3 workflow/bootstrap.py --harness claude
export PATH="$HOME/.local/bin:$PATH"
llm-work doctor
```

将 PATH 设置加入自己的 shell 配置，后续新终端即可找到命令。自定义安装目录则将相应 `--bin-dir` 加入 PATH。

`--harness` 选择 `codex`、`claude` 或 `cursor`；`all` 要求三种 CLI 都已安装，省略时沿用旧版 Codex 默认值。安装器按锁文件准备 npm 包和 Chromium，然后部署所选 CLI 的规则、技能与统一入口，最后检查。Claude / Cursor 不需要安装 Codex，也不改它们的账号设置。

默认不安装浏览器系统库；精简 Linux 缺少系统库时，可显式运行：

```bash
python3 workflow/bootstrap.py --harness claude --with-system-deps
```

该选项会调用 Playwright 的系统依赖安装器，可能需要 sudo。已有 Chrome / Chromium 时可以指定 `--browser-executable /absolute/path/to/chrome`；自定义浏览器与固定 Playwright 的兼容性需要实际验证。

常用选项：

```bash
# 只装 5 个工作流技能（选择 Codex 时保留普通 Codex 配置）
python3 workflow/bootstrap.py --harness claude --workflow-only

# 在独立位置试装，使用已经准备好的依赖
python3 workflow/bootstrap.py --harness claude --skip-deps --workstyle-home /tmp/workstyle-data --bin-dir /tmp/workstyle-bin

# 依赖准备完成后的重复安装或离线配置安装
python3 workflow/bootstrap.py --harness claude --skip-deps
```

`--workstyle-home` 默认使用 `WORKSTYLE_HOME`，未设置时为 `~/.local/share/workstyle`；保存插件快照和默认 CLI。自定义试装后，运行时也要设置同值的 `WORKSTYLE_HOME`。第一次安装将该 CLI 设为默认值；后续安装不改变默认选择，用 `llm-work use codex|claude|cursor` 切换。

`--codex-home` 仅用于 Codex，默认使用现有 `CODEX_HOME`，未设置时为 `~/.codex`。自定义路径试装不会更换当前会话的配置；实际启动该副本时需把 Codex 的 `CODEX_HOME` 指向相同目录。

重复运行不会覆盖同名用户技能或不同内容的个人约定。任一步失败都会以非零状态停止；安装按阶段进行，前面已经成功的阶段会保留，解决报错后重新运行即可。

### 旧源码目录已移走，仍留有技能和配置

旧版可能在 `skills/prototype` 报 `Existing destination left untouched`，或在 `workstyle.config.toml` 报 `Existing profile left untouched`。取得修复后的源码，沿用原安装选项重跑即可。无需删除链接、移走配置或补建 `workstyle-install.json`。例如三端安装已经完成 npm 和 Chromium 准备时可以运行

```bash
python3 workflow/bootstrap.py --harness all --skip-deps
```

如果只有 Codex，省略 `--harness all`。缺少安装记录时，安装器会核对旧版模板、工作规则、来源目录和浏览器 MCP。能确认来源时会先把原始 profile 保存到 `$CODEX_HOME/backups/workstyle-*/`，再迁移受管配置并保留模型、推理强度、界面和项目信任偏好。原来指定了自定义浏览器时，请沿用相同的 `--browser-executable`。

对五个工作流技能，安装器只修复指向 `workstyle`、`llm-work` 或 `llm-work-src` 目录中同一技能路径且缺少 `SKILL.md` 的符号链接。原指向会保存到 `$CODEX_HOME/backups/workstyle-*/skill-links.json`。

完整安装还会核对普通 Codex 配置中的浏览器 MCP、已知旧版的全局约定和同一旧源码目录下的九个基础技能。普通配置单独备份到 `$CODEX_HOME/backups/cli-baseline-*/`。如果浏览器仍指向旧 profile 中同一个已失效的 Playwright 入口，安装器可自动处理 Node 路径和 Playwright 浏览器版本路径的差异。其他参数和设置仍须匹配。

#### 旧浏览器 MCP 冲突

如果已看到 `Codex profile ready`，随后报 `Existing MCP definition left untouched: workstyle_browser`，重跑 `--update` 仍可能停止。迁移旧 profile 时可按需选择下面的方式。

- **保留普通 Codex 配置**。使用 `python3 workflow/bootstrap.py --harness all --skip-deps --workflow-only`。三端按精简模式安装，跳过普通 Codex 的配置和九个基础技能。
- **备份并重置普通 Codex 的浏览器 MCP**。如果希望继续完整安装，可以运行下面的命令。原来在 `workstyle_browser` 下单独设置的命令、参数、禁用状态、环境变量和工具限制会留在备份中。新定义使用 Workstyle 的默认隔离浏览器设置。其他 MCP 不在重置范围内。

```bash
python3 workflow/bootstrap.py --harness all --skip-deps --replace-legacy-browser
```

`--replace-legacy-browser` 仅适用于有可验证旧 profile 备份、普通配置尚未登记的迁移。它不会覆盖已登记后改动的服务，也不会成为后续更新的默认选项。需要重置时，安装器先把原始 `config.toml` 完整保存到 `$CODEX_HOME/backups/workstyle-browser-*/`，再单独替换浏览器表及其子表。请妥善保管含个人设置的备份。

#### 旧启动器和多端登记

如果 Codex 的两项静态检查都通过了，随后在 `installs/codex.json` 看到 `Installation belongs to another checkout`，请保留现有登记、插件和备份。安装器会先核对三端共用的启动器、登记和插件指纹。旧源码目录已不存在且命令目录相同时，重跑原安装命令就能自动迁移。

旧目录还在、无法访问或命令目录已变更时，确认要把这组登记转给当前源码后加 `--migrate-adapters`。三端完整安装且已有依赖时运行

```bash
python3 workflow/bootstrap.py --harness all --skip-deps --migrate-adapters
```

请沿用实际安装选项。只有一个旧登记时可以按需指定单端。多个旧登记需一起迁移。已经完成浏览器配置迁移的机器无需再次指定 `--replace-legacy-browser`。

迁移保留默认 CLI，把原登记、需要替换的链接目标和被更新的插件保存到 `$WORKSTYLE_HOME/backups/checkout-*/`，并用当前源码重新生成受管插件。更换命令目录时，安装器保留原目录中的命令。迁移选项仅本次生效。未登记的同名命令、损坏的登记或本地修改过的插件仍受保护。

## 工作、学习与恢复

日常只需记住 `llm-work`。进入项目文件夹后启动，它会先了解当前目录，再交给你安排任务：

```bash
cd /path/to/project
llm-work
```

| 场景 | 命令 |
| --- | --- |
| 自动了解当前目录并交接 | `llm-work` |
| 查看启动器版本 | `llm-work --version` 或 `llm-work version` |
| 预览或更新已安装的工具 | `llm-work update --dry-run` 或 `llm-work update` |
| 选择以后默认使用的 CLI | `llm-work use claude`（或 `codex`、`cursor`） |
| 仅本次切换 CLI | `llm-work --harness cursor` |
| 选择当前项目的原对话继续 | `llm-work resume` |
| 从其他位置打开指定项目 | `llm-work -C /path/to/project` |

`--version` 可简写为 `-V` 或 `-v`，无需登录或启动模型。能读取启动器仓库的 Git 信息时，括号内显示提交短号。`-dirty` 表示已跟踪文件有未提交改动。没有 Git 信息时只显示基础版本号。这里显示启动器源码版本，已安装插件的检查请用 `llm-work doctor`。

默认项目始终是运行命令时的当前目录，不会自动改成 Workstyle 配置仓库或父目录。`-C`（长名称 `--project`）也适用于其他子命令，例如 `llm-work resume -C /path/to/project`。目标目录必须已存在。

无具体请求时，启动器会发送一条以当前项目名称开头的交接请求。所选 CLI 先只读查看目录，再根据实际内容分流：

- **空目录或尚无实质项目内容**：说明目录状态，等待你安排新任务和预期交付。
- **已有项目内容**：读取项目说明、进展/重启/交接材料和任务记录，按需核对代码、数据、产物及 Git 状态；给出项目背景、当前进度、未完成事项和建议接手点，再由你选择继续哪项工作或安排新任务。

启动阶段只交接。即使只剩一个待办，也会等你指定。只读请求不改项目或任务记录。允许写入的多步骤工作在目标项目 `.workstyle/tasks/` 记录进展，简单问答和很小的修改无需记录。详见[项目交接指令](workflow/startup.md)。

需要特定操作时再使用以下选项：

| 场景 | 命令 |
| --- | --- |
| 直接恢复当前项目最近一次对话 | `llm-work resume --last` |
| 理清当前目标和下一步 | `llm-work focus` |
| 只在本地看主线摘要 | `llm-work focus --local` |
| 在新会话中按项目进展接手 | `llm-work continue` |
| 指定要接手的工作 | `llm-work continue --request "继续导出，核对行数"` |
| 持续推进一个明确目标 | `llm-work drive --request "修复导出，核对正常表和空表，只改本地"` |
| 不调用模型，查看本目录的占用情况和记录 | `llm-work drive --status` |
| 仅查原因 | `llm-work --request "只读排查导出失败的原因"` |
| 直接安排修复 | `llm-work --request "复现导出失败，修复并验证"` |
| 启动时提供学习主题 | `llm-work learn --request "学习主题"` |
| 复盘当前项目 | `llm-work retro` |
| 检查 Workstyle 安装 | `llm-work doctor` |

`--request` 直接传入你的要求。报错与参考材料对不上时，先核对触发动作、版本和证据。修复后从原入口重试，检查容易漏掉的失败情形，并说明实际验证到了哪一步。

`continue` 可以跨 CLI 接手。新会话先看项目进展入口，对照任务记录、交付物和当前差异。你的指定和限制优先。没有指定时按下面的情况处理。

- 只有一项明确且已获授权的工作可做时，接着做并沿用原记录。曾经缺少输入的任务先核实材料是否已到。暂停的任务等你明确要求恢复。
- 多项可做时列出选择。记录和当前文件冲突时先查证。没有恢复工作或明确要求变更任务状态前保留记录原状。
- 全部交付就说明已完成。如果附件已经交付，但主报告还缺原文，就说明缺哪份材料、收到后能做什么，保留附件任务的完成状态。

记录很多时，[任务技能](workflow/skills/workstyle-task/SKILL.md)可按需使用[只读索引](workflow/skills/workstyle-task/scripts/task_index.py)。它只查当前目录下 `.workstyle/tasks/` 顶层 Markdown 的文件头，按修改时间列出进行中、受阻和暂停的文件名。已完成、已被取代和未分类的文件各显示总数和最近三项。索引只辅助定位，仍需核对相关原文。启动器不会把记录内容拼进命令行。

`resume` 恢复当前 CLI 在本机保存的原对话。原生对话历史不会在工具之间转换。也可以在对话中明确要求教学、复盘或原型验证。各 CLI 的原生技能命令格式见其技能列表。

更新工作规则后优先新开会话或用 `continue` 接手；`resume` 保留原对话上下文，旧的非 Workstyle 会话可能没有最新规则。各 CLI 的规则载入差异见 [CLI 接入说明](workflow/HARNESSES.md)。

teach 与 retro 保留上游的显式调用策略，通过 `learn` / `retro` 入口或原生技能命令使用；不出现在默认提示词中的隐式技能清单不代表安装失败。

原来的 `codex-work` 命令仍可用，始终选择 Codex。旧格式 `codex-work work PROJECT [REQUEST]` 与 `continue/learn/retro PROJECT [REQUEST]` 继续兼容。旧格式中第一个位置参数仍是项目目录；使用新格式时，任务或主题通过 `--request` 提供，避免把文字误当成目录。`-C` 不能与旧位置目录同时指定。只给 `work` 或 `learn` 而不给请求时，也先自动了解目录再等待具体任务或学习主题。

任务记录与个人学习材料默认不纳入本配置仓库。跨机器继续同一任务时，另外同步目标项目的记录和所需产物；迁移配置本身不会迁移历史对话。

## 持续推进一个目标

先明确成果、验收方式和边界。推荐从交互模式开始。

```bash
llm-work drive --request "修复 CSV 导出，核对正常表、空表和中文列名。只改本地代码和测试，不发布。"
llm-work drive --status
```

第二条可以在另一个终端执行。它只看当前目录的锁和保存的主线。锁占用表示这个目录已有 `drive` 在运行，无法判断模型是否在等待权限。普通 CLI、其他目录和原生定时任务不受这把锁约束。

`drive` 把阶段成果作为进度汇报。遇到常规技术选择，自行决定并验证。某一步需要你的输入时，先做无依赖的部分。交付通过验收、你要求停下、到达限制或确实没有可推进的步骤时结束。已有暂停需要你明确要求恢复。不提供 `--request` 时，只有一项已确认且获授权的目标才能继续。普通启动、`focus`、`continue` 均不会自动切到此模式。

交互模式尝试使用 CLI 的原生目标能力，可用性取决于版本、模型和客户端设置。原生目标未建立时，可能在当前对话回合结束后等待输入。需要明确限制调用次数时，在**已信任的项目目录**运行前台多轮模式。

```bash
llm-work drive --rounds 3 --request "在本地修复 CSV 导出。验证正常表、空表和中文列名，不提交、不发布。"
```

- 每次启动都携带原请求，请写明完整目标。第一轮计入上限，每轮都会消耗所选 CLI 的模型额度。轮数不限制单轮耗时和费用。Claude 非交互模式会跳过工作区信任对话，配置校验失败也可能被忽略。三端的权限行为见 [CLI 接入说明](workflow/HARNESSES.md#持续推进的执行边界)。
- 只有模型明确请求继续，且同一任务留下新的进展和可做的下一步，才会再启动一次。缺少记录、状态冲突、目标变化、进展文字重复或 CLI 出错都会停。只读工作在一次调用中结束，不为续跑创建记录。始终需要模型验证实际交付物。
- 每轮显示回复、累计轮数、耗时与 CLI 退出码。前台可用 Ctrl+C 中止。退出码 `0` 表示收到符合协议的完成报告，`3` 表示达到上限或未确认完成。参数错误返回 `2`，CLI 自身的非零退出码原样传递。详情以终端输出为准。排除阻塞后可用 `continue` 或新的 `drive --request` 接手。
- 不会自动授权、安排下次启动、常驻后台或另存对话。CLI 自己的会话保存策略继续生效。`--dry-run` 可查看首轮参数，其中含用户请求，避免放入秘密信息。

## 整理思路与回到主线

在当前对话里直接说就可以。你不用维护一棵任务树。

| 你说的话 | AI 应该怎么接 |
| --- | --- |
| “我有点乱了。要不要做看板，或者多开几个会话？” | 先提炼困扰，区分已确认的目标、假设和备选。目标还不清楚时，给两个小例子供你判断 |
| “顺便解释下这个字段。” | 直接解释，保留已授权的原任务 |
| “这个差异值得深挖，查完回来。” | 记住原任务停在哪、查到什么程度足够、回来后先做什么。多层探索逐层带回结论 |
| “先记着这个点子，回到主线。” | 按要求暂存想法，把未解决的探索标清，回到仍有效的原目标 |
| “整理到这里就停。” | 说明进展和返回点，本轮停下，保留原状态 |
| “暂停这个任务，等我明确恢复。” | 允许写入时在原记录标为 `paused`，普通接手会跳过它。只读讨论无法持久保存暂停，下次会话仍会看到旧状态 |
| “以后改成只交付字段说明，原导出任务取消。” | 保留旧目标和改变原因，检查哪些结果可复用、哪些要重验。已被新任务取代的旧任务标为 `superseded` |

进入新会话可以带着想法来。

```bash
llm-work focus --request "我总忘记支线回来后该做什么，想加个看板。"
llm-work focus -C /path/to/project
```

`focus` 请所选 AI 在首轮只读梳理。即使只剩一项工作，也先给出建议并等待。`--request` 在这里是讨论材料。需要执行时直接在下一轮说明，或用 `continue` 接手。只读属于工作指令，实际文件权限仍由 CLI 控制。新会话只能依据当前项目的材料和你提供的内容。

### 不调用模型，查看已保存的主线

```bash
llm-work focus --local -C /path/to/project
```

本地查看只需本仓库入口和 Python。它显示可选的 `.workstyle/GOAL.md` 和未结束任务中的主线摘要，不读取个人 CLI 配置，不运行目标项目，不核验文件进度。不可与 `--request` 或 `--harness` 合用。旧记录无需迁移。缺少可识别的摘要会提示格式。用 `llm-work focus --local --check 任务名.md` 检查单个记录的文件头，只接受 `.workstyle/tasks/` 下的文件名，不打印内容或重写记录。

在允许记录的复杂工作中，AI 按需在[原任务记录](workflow/skills/workstyle-task/references/task-record.md)开头维护类似下面的内容。项目已有目标说明时沿用原文。多个任务需要共用目标且缺少现成入口时，才考虑单独的 `.workstyle/GOAL.md`。

```markdown
## 主线

- 目标：交付一份能从原表复算的报告
- 当前：两个汇总数不一致
- 支线：核对两表编号，找到首个差异即可
  - 返回：决定是否重算汇总
- 下一步：查看原表中编号 17 的记录
- 暂存：下次演示再考虑配色
```

摘要只识别文件头 2048 字节内的首节 `## 主线` 或 `## Focus`，放在标题和状态、更新时间之后。各条连续排列，标签见模板。详细证据、决策历史和私密信息不放进摘要。只读讨论只留在当前对话中，不会自动写入项目记录。

## 检查实际行为

```bash
python3 -m unittest discover -s tests -v
llm-work doctor
llm-work doctor --mcp

# Codex 专用诊断
python3 workflow/check.py
python3 baseline/check.py --mcp --codex
```

单元测试使用临时目录与惰性运行时替身，无需 Node、浏览器、Codex 登录或网络。`doctor --mcp` 会真实访问 DeepWiki、启动隔离浏览器、打开临时本地页面并验证交互。`--codex` 使用本次 CLI 提供的 `debug prompt-input` 检查普通 Codex 的技能发现，其他版本以实际帮助为准。这些诊断不会提交模型推理请求。

Codex 的 `doctor` 只看 Context7 配置。显式加 `--mcp` 或运行 `baseline/check.py --mcp` 时，会对已启用的官方端点做匿名样例查询，可能消耗匿名额度。未配置、禁用或自定义端点会跳过。结果只代表匿名访问能力，无需提供个人密钥。可选服务异常标为 `degraded`，不会单独使整次检查失败。遇到 `quota_exhausted` 或 `authentication` 时，优先切到对应版本的官方文档或源码，等访问条件变化后再试。

Codex 检查器支持 `--codex-home /path/to/codex`，即时报告写入 `workflow/check-results.json` 与 `baseline/check-results.json`，不提交 Git。Claude / Cursor 的 doctor 检查原生接口和插件完整性；Claude 另执行原生插件验证，MCP 检查报告打印到终端。MCP 接通不等于真实业务任务已验收。

Claude 使用浏览器工具时遇到 `400 unsupported_messages_request`，可先用 `llm-work --harness claude doctor` 检查旧插件，再按[工具名排查与升级说明](workflow/HARNESSES.md#claude-浏览器工具名与-400-错误)核对完整名称长度。

## 更新已有机器

本版安装会分别保存各个工具的安装选项。可以在业务项目中直接运行以下命令。

```bash
llm-work version
llm-work update --dry-run
llm-work update
llm-work doctor
```

默认只在启动器所属的克隆目录获取当前分支已配置的上游分支，并执行快进。确认信任该上游后使用，更新会运行新版本的安装器。不会切换分支、推送、自动暂存个人改动或修改调用命令的业务仓库。没有上游、固定在标签、存在本地改动（包括未忽略的新文件）、本地领先或分叉时会停止。

随后按原选项逐个运行 `workflow/bootstrap.py --update` 并检查。默认覆盖当前 `WORKSTYLE_HOME` 中本仓库已登记的所有适配，保留默认工具、各自的精简模式、自定义浏览器、命令目录和 Codex 配置目录。自定义 `WORKSTYLE_HOME` 时仍需设置该环境变量。不会新增其他 CLI 或更新 CLI 本身。

Codex 会在 `$CODEX_HOME/workstyle.config.toml` 中保存个人偏好。更新时保留 `model`、`model_reasoning_effort`、`[tui]` 和各项目的 `trust_level`。安装器会核对原始安装记录，工作规则、审批策略、沙箱或 MCP 等受管设置有改动时会停止。配置需要重写时，旧文件会先备份到 `$CODEX_HOME/backups/`。

| 场景 | 命令与行为 |
| --- | --- |
| 只预览 | `llm-work update --dry-run` 从本地读取安装记录、检查来源并列出安装命令，不联系上游或执行安装 |
| 只刷新一种适配 | `llm-work update --harness claude`，可换成 `codex` 或 `cursor`。启动器源码仍由各工具共用 |
| 已手动切换版本、使用标签或本地开发改动 | `llm-work update --no-pull` 直接应用当前源码，仍会安装依赖并写入配置 |
| 已备好锁定依赖和浏览器 | `llm-work update --skip-deps`，仍会拉取源码。离线更新同时传 `--no-pull --skip-deps` |

上游快进和各项安装分阶段执行。即使上游没有新提交，也会重新检查和应用安装。任一阶段失败会返回非零状态，已快进的源码和已完成的阶段保留。解决错误后用 `llm-work update --no-pull` 重试，需要时按下节回退。

### 旧版首次迁移或手动更新

旧启动器没有 `update`，旧登记也没有完整的安装选项。在原克隆目录取得包含新命令的版本，再按原选项为每个已装工具执行一次登记。以下示例适用于跟踪分支的完整 Claude 安装。

```bash
git status --short --branch
# 确认工作区干净、上游分支包含所需版本后执行
git pull --ff-only
python3 workflow/bootstrap.py --harness claude --update
llm-work update --dry-run
```

如果所需版本已在本地，跳过拉取。原来是精简安装时务必加 `--workflow-only`，自定义路径沿用原来的 `--workstyle-home`、`--bin-dir`、`--codex-home` 和 `--browser-executable`。仅在三端都已安装且选项相同时用 `--harness all`。受管插件或配置存在个人改动时先处理冲突。用户其他模型配置、provider 和其他 MCP 会保留。

如果此前固定在旧标签、`release/v1.1.0-beta.1` 或 `feature/project-drive`，请先确认工作区干净、没有尚未合入主线的个人提交。要改为跟踪主线，在原克隆目录依次执行 `git fetch origin`、`git switch main`、`git merge --ff-only origin/main` 和 `git branch --set-upstream-to=origin/main main`，再按上面的步骤登记选项。旧启动器因 Codex 偏好拒绝预检时，也可先这样更新源码。已登记选项的安装只需再运行 `llm-work update --dry-run` 和 `llm-work update --no-pull`。

启动器与 Codex 技能链接直接指向仓库。共享规则写入 Codex profile，Claude / Cursor 使用生成的插件快照。改过规则或技能后，更新对应安装并新开会话。

通用安装记录与插件备份位于 `$WORKSTYLE_HOME/installs/` 和 `backups/`。Codex 另有 `$CODEX_HOME/workstyle-install.json`、`baseline-install.json` 与 `backups/`。常规更新不会强制覆盖个人修改。遇到无登记的旧浏览器配置时，可按[旧浏览器 MCP 冲突](#旧浏览器-mcp-冲突)处理。

仅升级统一入口而保留已有 Codex profile 时，可运行 `python3 workflow/adapter_install.py --harness codex`；不会修改原 profile。

命令已从 `workstyle` 更名为 `llm-work`。更新安装器会先创建新入口，再移除指向本仓库旧入口的受管链接；同名个人文件或其他仓库的链接不会删除。默认工具、插件与项目任务目录继续使用原有记录。`WORKSTYLE_HOME`、`.workstyle/tasks/` 和 Codex profile 名称属于内部存储约定，日常只需使用 `llm-work`。

旧 Codex 安装若没有状态记录，参见[旧源码目录已移走，仍留有技能和配置](#旧源码目录已移走仍留有技能和配置)。计划移动克隆目录时，先按下节撤回原安装，再从新位置安装。已经移动且只剩通用登记冲突时，参见[旧启动器和多端登记](#旧启动器和多端登记)。

## 回退与卸载

回退到同样使用 `llm-work` 入口的旧版本时，在干净工作区切换到已验证的 tag / commit，再运行 `python3 workflow/bootstrap.py --harness claude --update`（替换为所用 CLI）。安装状态会验证当前受管文件仍是上一次安装的内容，随后按旧版本重新生成。

回退到 `v1.1.0-beta.1` 等只校验整个文件的旧版时，Codex 安装器会拒绝带有个人偏好的 profile。请先在仓库外安全备份并移出 `$CODEX_HOME/workstyle.config.toml`，按原安装选项重新生成，再逐项迁回需要的偏好。旧版下再次更新前也需要先处理这些偏好。

若回退到命令更名前的版本（包括多 CLI 版本 `422fcb4` 和仅支持 Codex 的早期版本），先用当前版本的 `adapter_install.py --harness 工具名 --uninstall` 依次卸载所有已登记的统一适配，再切换代码并按目标版本安装，避免留下指向已不存在文件的 `llm-work` 链接。目标版本使用自己的命令名，例如 `422fcb4` 使用 `workstyle`。内部 Codex profile 的撤回按下方专用步骤处理。

卸载 Claude / Cursor 适配（替换工具名）：

```bash
python3 workflow/adapter_install.py --harness claude --uninstall
```

这会把未被修改的受管插件移到 `backups/`，再删除安装记录。其他适配仍在使用时保留共享入口；默认选择与备份保留。确认无需恢复后可自行删除备份。自定义安装传入相同的 `--workstyle-home` 与 `--bin-dir`。

迁移旧登记中途停止时，先用相同的安装命令继续。新旧源码的登记并存时，单端卸载会为保护共享启动器而停止。要退回原源码版本，请完成迁移后按上面的方法逐个卸载新适配。恢复旧源码目录后可用原版安装器重新登记。需要核对原始内容时，保留历次 `checkout-*/` 下的 `installs/`、`links.json` 和 `plugins/`。Codex 配置有自己的回退步骤。

撤回普通 Codex 配置时，使用安装输出的实际备份目录：

```bash
python3 baseline/apply.py --restore /path/to/codex/backups/cli-baseline-TIMESTAMP-ID
```

回退会恢复原始配置字节和安装状态，删除该次新增的技能链接；若安装前没有 `config.toml`，恢复到不存在。安装后文件有本地修改时拒绝覆盖。多次配置变更的备份应按逆序恢复；不要删除仍需回退的备份。

随后移除 Workstyle 自己的 profile 和链接：

```bash
python3 workflow/install.py --uninstall
python3 workflow/adapter_install.py --harness codex --uninstall
```

自定义安装时传入同一组 `--codex-home` 和 `--bin-dir`。卸载会拒绝删除安装后由用户修改过的 profile。请先在仓库外备份该文件，再将其移出配置目录，随后重试卸载。浏览器缓存、仓库、其他技能和账户信息保留，是否删除依赖目录由你决定。

如果安装器迁移了无记录的旧 profile，请保留全部备份。完整回退时先按上面的顺序恢复普通配置，再执行 `workflow/install.py --uninstall`。如果曾单独备份浏览器表，第一步会暂时恢复到移除旧表后的配置，第二步才会从 `workstyle-browser-*/config.toml` 还原原始文件。最后一步同时还原迁移前的 profile、旧基础技能链接和原有的登记状态。精简安装只需撤回工作流和对应适配。

卸载时，`workflow/install.py --uninstall` 会将自动修复过且仍指向本次安装的技能链接恢复到原指向。旧源码已移走时，恢复的链接仍会失效。若你后来替换了该链接，卸载会停止并保留现状。

## 依赖与来源

`@playwright/mcp` 固定为 0.0.85，完整 npm 依赖由 `workflow/browser/package-lock.json` 固定。上游技能随仓库保存，无需部署时克隆其最新分支。来源 commit、原始哈希和本地适配分别在 `workflow/sources.json`、`baseline/sources.json`。

科研技能的 RDKit、统计、绘图与 PDF 等依赖按具体任务准备，不由配置部署统一安装。长期维护步骤见 [维护指南](CONTRIBUTING.md)。
