# Scientist Subagents

把任务拆成可独立验收的工作，按依赖、文件归属和可用并发名额分批派发。**优先匹配科学家的专长，同等匹配随机抽取。** 主代理把科学家代号填入原生 `spawn_agent.task_name`，把职责写入 `message`，最后核验并汇总结果。

这是一个采用 MIT 许可证的本地 Codex skill。根据[官方子代理说明](https://learn.chatgpt.com/docs/agent-configuration/subagents)，本地 Codex 默认支持子代理，用户直接要求或适用的项目、技能指令可以触发派发。**本技能仅在用户明确调用 `$dispatch-scientist-subagents` 时启用。**

## 1. 环境要求与兼容范围

- 已安装并登录 Codex。派发规划和名称脚本需要 Python **3.10+**，只读环境检查器需要 Python **3.11+** 的标准库 TOML 解析器。
- 当前会话必须提供支持 **`task_name` 和 `message`** 的 `spawn_agent`，并能通过原生工具列出子代理、交换消息、等待结果和中断或停止任务。
- `multi_agent` 和 `multi_agent_v2` 仅用于诊断 CLI 版本差异。开关关闭、已弃用或未列出时，仍需检查当前会话的原生工具。
- 沿用 Codex 当前登录、权限和子代理默认设置。无需额外的 MCP 服务、独立 API key、Python 第三方包或每位科学家的 agent 配置文件。

## 2. 安装

推荐直接把本仓库克隆为一个完整的 skill 文件夹。根据[官方技能文档](https://learn.chatgpt.com/docs/build-skills)，当前用户级发现路径为 `~/.agents/skills`。

### Windows PowerShell

```powershell
New-Item -ItemType Directory -Force -Path "$HOME/.agents/skills" | Out-Null
git clone https://github.com/Aexplorer1/Scientist-Subagents.git "$HOME/.agents/skills/dispatch-scientist-subagents"
python "$HOME/.agents/skills/dispatch-scientist-subagents/scripts/check_environment.py"
```

如果系统的 Python 命令是 `py`，把最后一行开头的 `python` 换成 `py -3`。

### macOS / Linux

```sh
mkdir -p "$HOME/.agents/skills"
git clone https://github.com/Aexplorer1/Scientist-Subagents.git "$HOME/.agents/skills/dispatch-scientist-subagents"
python3 "$HOME/.agents/skills/dispatch-scientist-subagents/scripts/check_environment.py"
```

已有同名文件夹时，请先检查现有内容，不要直接覆盖。配置了其他技能目录的客户端也可安装到它实际扫描的路径，例如部分现有安装使用的 `$CODEX_HOME/skills`（默认 `~/.codex/skills`）；同一 skill 只保留一份，避免重复发现。

也可以在 Codex 中让内置安装器安装，明确发送：

```text
请使用 $skill-installer 从 Aexplorer1/Scientist-Subagents 安装 skill，
仓库路径为 .，安装名为 dispatch-scientist-subagents。
请明确使用 --method download，并确认 scripts/、agents/ 和 references/ 子目录完整。
```

本机安装器实测：`--path . --method git` 的稀疏检出会漏掉子目录，虽然输出安装成功，skill 实际并不完整。请使用上面的完整 `git clone`，或明确指定下载模式；下载失败时不要盲目回退到此 Git 稀疏检出方式。

## 3. 检查当前会话和本地配置

### Python 与 CLI 路径

默认在 `PATH` 查找 Codex CLI。找不到时可以用 `--codex-bin` 指定可执行文件，路径含空格时加引号。显式路径无效时，检查器会报告检查不完整，避免误用另一份 CLI。

macOS 上，若启动检查器的 Python 低于 3.11，检查器会尝试使用 `~/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3`。若该解释器不存在，请自行指定 Python 3.11+。下面是本机 ChatGPT 桌面版的示例，安装位置可能随版本变化。

```sh
python3 "$HOME/.agents/skills/dispatch-scientist-subagents/scripts/check_environment.py" \
  --codex-bin "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
```

| 退出码 | 含义 |
| --- | --- |
| `0` | 本地静态检查通过。开关关闭或未列出只显示 `WARN`，仍需核对会话能力。 |
| `1` | 明确缺少必要文件或解释器，配置禁用了子代理或本技能，或并发上限只有一个。 |
| `2` | 检查未完成。找不到 CLI 时显示 `INCOMPLETE`，配置类型错误、命令失败或超时会显示 `ERROR`。 |

检查器只执行 CLI 的 `--version` 和 `features list`，不会创建子代理、修改用户配置或提交模型任务。

### 确认当前会话能否命名

在准备使用 skill 的会话里，可以先发送以下只读请求。

```text
请只检查当前会话暴露的原生工具定义，不创建子代理、不修改配置。
确认 spawn_agent 是否接受 task_name 和 message，能否列出子代理、交换消息、
等待结果和中断或停止任务。
如果缺少任何一项，请明确指出。
```

实际派发以当前会话的工具定义为准。即使 `multi_agent_v2` 关闭，只要工具、参数和可用名额齐全就可以派发，无需为消除警告而改配置。即使两个开关都开启，缺少 `task_name` 或其他必要能力也必须停止并报告。

Codex CLI 0.180.0 的[工具定义](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/tools/handlers/multi_agents_spec.rs#L155-L182)和[工具注册逻辑](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/tools/spec_plan.rs#L1843-L1878)允许不同的结果回传方式。主代理应按当前工具说明收取最终回复或指定原生回报渠道。收到 `wait_agent` 通知时，仍需确认每个子代理的实际结果。

### 本地配置排查

检查器直接读取 `$CODEX_HOME/config.toml`（默认 `~/.codex/config.toml`），无法还原所有项目、组织和会话级覆盖。若检查报告子代理已禁用或并发上限不足，可核对已有的 `[agents]` 表。以下为示例，无需为正常工作的会话新增配置。

```toml
[agents]
enabled = true
max_concurrent_threads_per_session = 3
```

根据[官方配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)，`max_concurrent_threads_per_session` 限制同时打开的子代理数量，不含主代理。检查器也识别旧名 `max_threads`。未配置时由宿主决定上限。两个子代理并行需要至少两个可用名额。

若同一份配置显式禁用 `agents.enabled` 又启用 `features.multi_agent_v2`，检查器会提示冲突。[Codex CLI 0.180.0 的配置逻辑](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/config/mod.rs#L1905-L1940)允许后者覆盖前者。此时请以当前会话为准。

若报告本技能被禁用，请检查 `[[skills.config]]`。每条规则用 `name = "dispatch-scientist-subagents"` 匹配同名技能，或用 `path` 指向这份安装的 `SKILL.md` 绝对路径。**最后一条匹配规则生效**。同时指定两种选择器或未指定有效选择器时，检查器提示并忽略该条。手动更改配置后请重启客户端并开启新会话。

## 4. 使用与验收

确认当前会话具备必要工具后，明确发送以下请求。此步骤会实际派发并消耗模型用量。

```text
$dispatch-scientist-subagents
请用两个只读子代理分别检查当前项目的依赖清单和测试入口。
每个子代理只报告发现，不修改文件。等待两个结果，再汇总。
```

分开检查派发、结果和界面显示。

1. 主代理确实调用原生工具创建了两个子代理。
2. `task_name` 使用脚本返回的不同小写科学家代号，职责在 `message` 中。
3. 主代理收齐并核验两个结果后再汇总。
4. 在桌面版活动视图或 CLI 的 `/subagents` 中单独核对显示。客户端可能显示昵称或标题，不能仅凭原生任务名推断侧边栏文字。

只在回复里写出科学家名字不算通过。若任务只有一条依赖链，skill 应说明不适合并行。子代理继承当前会话的沙箱与审批设置，消息里的只读要求不会创建独立的只读沙箱。

## 5. 如何拆分与派发

用户只需说明目标和限制。主代理负责识别依赖、确定每项交付物的验收方式、整理输入并调用 [规划器](scripts/plan_dispatch.py)。规划器每次只计算当前可以派发的任务，输出能交给原生工具的参数。计划本身不会创建代理。

以“让重复的完成事件保持幂等，补回归测试和说明”为例。先确认接口规范，未确定的行为由主代理澄清。规范已确定时可以这样拆分。

| 工作 | 输入与写入边界 | 验收条件 |
| --- | --- | --- |
| 实现状态转换 | 读取规范，只改 `src/retry.py` | 逐步核对成功、重复成功、迟到的失败事件 |
| 编写回归用例 | 只依据规范写 `tests/test_retry.py` | 每个预期状态都能追溯到规范。等实现稳定再联调 |
| 更新调用说明 | 只依据规范写 `docs/retry.md` | 示例状态与规范一致 |
| 集成验收 | 前三项交付并核验后，由主代理检查 | 跑回归测试，核对文档和真实行为 |

若有两个空位，第一批可以同时派发实现和用例。任一项结束且有空位时即可补入文档任务。若测试作者需要直接读取正在修改的实现，则应增加对实现的依赖。单条依赖链由主代理自行处理。

### 本地预览

在仓库根目录运行。示例使用假设的文件和会话状态，命令只读，不消耗子代理用量。

```sh
python3 -B scripts/plan_dispatch.py --catalog
python3 -B scripts/plan_dispatch.py references/example-plan.json
```

可将 [示例计划](references/example-plan.json) 换成 UTF-8 JSON 文件，或用 `-` 从标准输入读取。Windows 可使用 `py -3`。路径有空格时加引号。

| 输入 | 含义 |
| --- | --- |
| `free_slots`、`agents` | 宿主当前剩余的子代理名额，以及 `list_agents` 返回的代理条目或任务路径列表。已占名额只扣一次。 |
| `tasks` | 完整任务列表。每项写明 `id`、`role`、`objective`、`reads`、`deliverable`、`verify`。无文件输入时用 `reads: []` 加文字 `scope`。 |
| `writes`、`needs`、`specialty` | 任务可选字段，分别表示独占写入范围、依赖任务 ID 列表和一个最匹配的专长标签。省略 `writes` 默认只读。 |
| `constraints` | 可写在全局或单个任务中。按会话要求写明限制和结果回传方式。 |
| `running`、`failed`、`verified` | 前两项把任务 ID 映射到代理路径。最后一项保存主代理核验过的交付摘要，派发消息只列出直接依赖的摘要。宿主仍可能传入其他会话上下文。 |
| `reserved` | 首轮可省略。后续原样传回上次输出的完整对象。每个代号对应一项尚未核验的任务 ID 或 `null`。两者都不会再被抽中。 |

同一路径可以并发读取。涉及写入时，文件、目录及其子路径会互相排斥。路径按工作区相对位置比较，统一大小写与分隔符，不展开通配符。符号链接、数据库、端口等共享资源由主代理识别并串行安排。

### 读懂计划

- `dispatch` 时，主代理只把每项 `assignments[].spawn_agent` 传给原生工具。调用成功后记录实际任务路径。`deferred` 会标注等待依赖、文件占用、名额不足或失败。
- 代理结束后从 `running` 移除，保留 `reserved`。尚未核验的任务会出现在 `awaiting_review`，不会再次派发，也不会解锁下游。即使仍可派发其他任务，主代理也要检查这份待验清单。
- `primary` 由主代理完成指定任务。`review` 核验结果或确认派发状态。`wait` 等待任务或可用名额变化。`blocked` 先处理失败。`complete` 表示各任务已核验，仍需完成整体检查。
- 确认代理已停止或未能启动后才标记 `failed`。这会释放读占用，保留可能残留改动的写入范围。同一代理补做时沿用原身份。若需替换，先用含失败记录的快照规划一次。检查残留改动后，把新返回的 `reserved` 原样保留，从 `failed` 移除待重试项再规划。
- 输入不完整、循环依赖、代号不足等错误返回退出码 `2`，不输出部分派发结果。脚本不保存状态，每次重新规划都需要最新会话快照。

## 6. 科学家画像

首批为 23 个代号中的 3 位建立[有史料依据的画像](references/scientists.json)。其余代号仍可使用，未收录的人物保持中性。每条记录将历史领域、具体成果和来源与现代任务标签、建议方法分开。性格描述是从研究方式中提炼的工作偏好，不代表对本人心理的判断，也不会增加模型权限或能力。

| 代号 | 史料依据 | 在任务中的用法 |
| --- | --- | --- |
| `turing` · 艾伦·图灵 | [计算模型与转移规则](https://plato.stanford.edu/entries/turing-machine/)、[模仿游戏](https://academic.oup.com/mind/article/LIX/236/433/986238) | 状态机推演、算法边界、可观察的评价标准 |
| `curie` · 玛丽·居里 | [重复测量与条件对照](https://history.aip.org/exhibits/curie/resbr1.htm)、[追踪异常并发现钋与镭](https://history.aip.org/exhibits/curie/resbr2.htm) | 复现问题、设计对照试验、隔离异常来源 |
| `feynman` · 理查德·费曼 | [费曼图](https://www.feynmanlectures.caltech.edu/I_89.html)、[物理讲义](https://www.feynmanlectures.caltech.edu/I_01.html)、[航天飞机可靠性调查](https://www.nasa.gov/history/rogersrep/v2appf.htm) | 画清交互关系、举例说明机制与局限、核查可靠性证据 |

规划器先确定这一批可并行的任务，再尽量让更多任务匹配专长。比如 `curie` 和 `feynman` 都能承担 `anomaly-analysis`，但同批还有一项只有 `curie` 匹配的 `testing`，就把异常分析让给 `feynman`。同等匹配或无人匹配时，沿用 `secrets.SystemRandom().sample()` 随机抽样。多个同等需求争用一个专家时也随机决定优先顺序。未指定专长的任务使用剩余代号。

匹配结果的 `basis` 展示具体史实和来源，未匹配时为 `null`。后续新增画像时，先核对人物身份与原始研究、大学档案或权威科学史资料，再填写 `field`、`achievement`、`source`、`tags` 和 `method`。同一人物的每个标签只指向一条依据。检查器校验结构，史实与来源的对应关系需要人工核对。

## 7. 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 找不到 skill | 确认安装文件夹内直接包含 `SKILL.md`，检查客户端实际发现路径、技能是否禁用，重启后新建会话。 |
| 默认没有自动触发 | 设计如此：`agents/openai.yaml` 中 `allow_implicit_invocation: false`，请显式调用。 |
| 有子代理却不能命名 | 按第 3 节检查当前 `spawn_agent` 是否有 `task_name`。缺少时停止派发，换用支持该参数的客户端或会话。 |
| Python 找不到 | 安装 Python 3.11+；Windows 可用 `py -3`，macOS/Linux 常用 `python3`。 |
| 名称生成失败 | 名称池共有 23 个代号，派发前保留已用代号。独立使用 `pick_names.py` 时可重复传入 `--exclude NAME`。耗尽时停止并报告。 |
| 并发不足 | 减少并行数量或分波次执行，遵守宿主真实并发限制。 |

## 开发验证

在仓库根目录用 Python 3.11+ 运行完整测试。低版本解释器会跳过环境检查测试。若 macOS 的默认 Python 版本过低，可将下面的 `python` 替换为第 3 节中的内置解释器路径。

```sh
python -m unittest discover -s tests -v
```

测试覆盖显式调用、候选池与随机抽样、专长匹配和来源、依赖与文件冲突、跨批次排除和重试、路径与配置匹配、CLI 诊断和错误脱敏。GitHub Actions 配置了 Windows、macOS、Linux 上的 Python 3.11 和 3.13 测试。CI 不启动模型会话，第 4 节需单独验收。

仓库根目录就是 skill 根目录；`agents/openai.yaml` 是技能显示元数据，不是 `[agents]` 配置，也不能注册原生工具。

2026-12-28 在 macOS 26.6、Apple Silicon 上做了两轮不同范围的检查。

- 环境检查基线覆盖 Codex CLI 0.180.0 和桌面内置 0.180.0-alpha.5.1。两者在 `multi_agent_v2` 关闭时均通过静态检查。用临时用户目录对照原生 `skills/list`，两版各 18 组配置的启用状态均与检查器一致。
- 派发验收实际并行启动了 `feynman`、`curie` 和 `turing`，三者均返回只读结果。针对验收发现的待核验任务、失败后释放读取范围、同等需求争用专长等问题，修正后用本地快照回放和自动化测试复核。侧边栏文字尚未单独验收。
