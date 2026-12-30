# Scientist Subagents

把科学家的研究方法用在 Codex 子代理分工里。**27 位科学家、31 种有史料依据的核验方法**。每种方法都有适用条件、要追问的问题、应交回的证据和可能推翻结论的反例。

安装后，在自己的项目里显式调用，用平常的话说明目标即可。

```text
$dispatch-scientist-subagents 只读审查这次改动，找出可能影响合并决定的问题，给出能复现的最小例子。
```

想先判断分工是否合适，可以在请求末尾加上“先给方案，不创建子代理”。主代理会先说明各项工作、需要的证据和依赖关系。实际执行时再核对当前会话的可用名额。

也可以在本技能仓库里试一份有已知答案的样例。

```text
$dispatch-scientist-subagents 只读看看仓库里的虚构事件样例，每个事件都恰好入账一次吗？
```

主代理会从[样例说明](references/example-investigation.json)弄清什么算接收、什么算入账，再把问题拆成逐笔核对、重试追踪和证据范围检查。即使事件和入账总数相同，仍要检查某个事件多记、另一个漏记的可能性。用户无需记住代号、专长标签或方法编号。

[样例数据](references/example-events.csv)是虚构的。实际派发会消耗模型用量。只想预览任务分配时，运行 `python3 -B scripts/plan_dispatch.py references/example-investigation.json`。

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

检查器按两个子代理并行验收。上限为 1 时，这项检查会报告名额不足。若会话仍提供原生工具且有一个空位，可以按用户要求派出一位专职代理。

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

### 一句话如何变成可执行的任务

主代理结合对话、已有规范和当前材料，确认对象、已知事实、限制和验收标准。它会把遗漏的检验步骤补进各自的派发消息，保留原问题的范围。只有现有资料无法解决且会改变交付结果的问题才需要追问。以下三句话都提到重试，交付物各不相同。

| 用户说 | 主代理怎样安排 | 需要避免的误判 |
| --- | --- | --- |
| 重试会不会多扣一次？ | 核对同一订单下的不同扣款流水，再追踪确认丢失后的重放路径 | 两行日志可能对应同一笔扣款。只有请求日志时说明缺哪一环 |
| 把重试修好，补测试和调用说明 | 依据既定规范分开修改实现、编写用例和说明，最后集成验收 | 用例设计阶段不能提前读取仍在改动的实现 |
| 给新人讲清楚为什么重试不会多扣 | 先核实前提，再用同一请求重试和新购买作对照 | 如果前提缺乏依据，指出证据边界。解释请求不会授权修改代码 |

更多细节见[短请求示例](references/short-requests.md)。用下面的命令可以离线预览哪些方法可能适用。

```sh
python3 -B scripts/plan_dispatch.py --suggest "这版真的变快了吗？"
python3 -B scripts/plan_dispatch.py --suggest "检查对账和重试逻辑"
```

第一条建议检查测量波动，`requires` 提醒主代理确认是否有同等条件下的重复读数。若手里只有一张平均耗时截图，可以说明截图显示的差异，但不能据此宣称稳定提速。第二条同时匹配逐笔核对和状态追踪，保留两种候选。也可以用 `--suggest -` 从标准输入读入 UTF-8 文本。预览只在本地匹配技能画像中的中英文短语，不读取目标项目的业务文件、调用模型或创建代理。“跳过以下操作：检查重试，分析慢请求”是一份排除清单。“先不看重试，优先检查慢请求”则有新的检查目标。短语规则只能识别部分表达，语境、隐含指代和最终取舍由主代理判断。

当短语没有命中时，主代理会先想清楚什么证据能改变结论，再查阅方法库。例如“手机显示早两秒，能认定先发出吗？”的关键是时钟偏差能否逆转先后顺序。主代理可以据此选择 `clock-order`，不需要用户了解这个编号。证据仍不足时，就报告当前能确认的范围。

### 拆分和验收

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
| `free_slots`、`agents` | 前者是当前剩余的子代理名额。后者合并 `list_agents` 的当前条目与本线程已知的历史路径。历史路径只传名称，用于排除重名，不额外扣减空位。 |
| `parent_path` | 当前主代理的完整路径，默认 `/root`。嵌套任务应填写实际父路径，例如 `/root/team`。 |
| `tasks` | 完整任务列表。每项写明 `id`、`role`、`objective`、`reads`、`deliverable`、`verify`。无文件输入时用 `reads: []` 加文字 `scope`。 |
| `requested_workers` | 仅在用户明确指定参与的子代理总人数时填写。数值应与普通任务数或核验方法数一致，每轮保持不变。它约束总人数，`free_slots` 约束当下并发。 |
| `delegate_single` | 仅当用户明确要求派一位专职代理时，在顶层设为 `true`，并提供一项独立的普通任务。默认单项由主代理完成。没有空位时等待，不改变读写权限。 |
| `writes`、`needs` | 可选的独占写入范围和依赖任务 ID 列表。省略 `writes` 默认只读。 |
| `specialty` | 普通任务默认按目标和交付物匹配。显式填写标签可指定专长，填 `null` 关闭本项推断。 |
| `focus` | 普通任务可直接给出针对本任务的 `question`、`method`、`evidence` 或 `challenge`。每项写一行。只采用填写的建议，防止通用模板把已排除的工作加回来。必做的验收仍写在 `verify`。 |
| `constraints` | 可写在全局或单个任务中。按会话要求写明限制和结果回传方式。 |
| `running`、`failed`、`verified` | 前两项把任务 ID 映射到代理路径。最后一项保存核验过的交付摘要或核验报告。普通任务只向直接依赖它的后续任务传递摘要。宿主仍可能传入其他会话上下文。 |
| `unsent` | 仅列出本轮已规划但确定从未调用原生工具的任务 ID，重新规划时传一次。已经尝试、状态不明、已知占用的名称一律保留。 |
| `reserved` | 首轮可省略。后续原样传回上次输出的完整对象。每个代号对应一项尚未核验的任务 ID 或 `null`。两者都不会再被抽中。 |
| `task_state` | 普通任务首轮省略，之后与 `reserved` 一起原样传回。按任务记录已发出的指令范围、执行者、阶段、尝试次数和已确认的交付摘要指纹。 |
| `review_state` | 仅用于共同命题核验。首轮省略，之后与 `reserved` 一起原样传回，保存命题范围、执行者、尝试次数和已核验报告的指纹。 |

同一路径可以并发读取。规划器按目录层级检查写入占用，涉及写入时，文件、目录及其子路径会互相排斥。路径按工作区相对位置比较，统一大小写与分隔符，不展开通配符。符号链接、数据库、端口等共享资源由主代理识别并串行安排。

例如“派一个科学家守着 GitHub Actions，我继续改代码”，主代理会把仓库、提交号、运行编号、需要核对的测试组合、通知条件和停止条件写进一项只读任务。监看者报告状态变化和日志证据，主代理继续开发。监看本身不授予重跑或修改工作流的权限。

例如“请三位审查者分别核对入账、重试和观测边界，可以分批”。主代理会准备三项检查并设置 `requested_workers` 为 3。只有两个空位时先派两位，最后一项仍交给第三位子代理。若用户要求三位同时运行，还需要确认同一时间有三个空位。执行失败后的替补可能增加启动次数，实际报告要区分完成任务的人数和尝试次数。

并发空位与未使用的代号分别计算。例如长会话已用 22 个代号，目前有 3 个空位，需要处理 8 项独立工作。首批可以安排 3 项，但后面还剩 5 项，未使用的代号只剩 2 个。规划器会在第一次发送前提示 `name_pressure`。该预估限于没有其他在途任务、待办相互独立且只受容量限制的情况，假设每批一起完成、下一批可用空位相同，并扣除可能由主代理完成的最后一项。它不会预占后续代号或改变用户要求的人数。若同时标记 `depends_on_batching`，只差一个新代号，实际完成顺序可能让最后一项由主代理接手。此时预估不代表一定会耗尽。明确指定总人数时，若代号池无法满足整个计划，规划器会在首批抽名前报告短缺。

例子中，如果 `/root/turing` 的提案确定没有发出，刷新列表却出现了 `/root/other/turing`，可传入对应任务的 `unsent`。规划器会解除任务与写入范围的绑定，保留 `turing: null` 防止重名。若已看到目标路径本身、其子路径，或者无法确认是否发出，则应先核对宿主状态。

### 读懂计划

- 普通任务省略 `specialty` 时，`specialty_hints` 记录从 `objective` 和 `deliverable` 命中的方法、字段和短语。只命中一种方法时参与选人，多种候选通常留给主代理判断。文件名、角色、其他任务的结论不会用来推断专长。
- 若目标明确涉及某种交付物，且 `deliverable` 去掉常见量词和简单修饰词后恰好是这种成果的名称，可以据此消除歧义。例如“给重试逻辑补回归用例”配合“一套可执行的回归测试”，会选择用例设计并标注 `selected_by: named_artifact`。“报告中引用旧的回归测试”则不会凭末尾几个字要求编写测试。
- 例如“只查重复扣款，不查漏单”仍适合逐笔核对，但完整对账模板会超出范围。识别到这类限制时，`needs_focus` 提示主代理具体写出“按订单核对不同的已提交扣款流水，排除同一流水重复记录”。发送前仍需检查每条消息。专长匹配不会增加权限、额外创建任务或替用户决定业务规则。
- 如果两项只读任务除了角色名以外几乎完全相同，`warnings` 会提示 `repeated_read_only_task`。同一条件下，两种方法改写后连问题、做法、证据和反例都一样时，`assessment.warnings` 会提示 `repeated_check_design`。主代理可以保留有意的独立复验，或在发送前改掉重复的分工。单纯阅读同一份材料不会触发提示。
- `dispatch` 时，主代理只把每项 `assignments[].spawn_agent` 传给原生工具。调用成功后记录实际任务路径。`deferred` 会标注等待依赖、文件占用、名额不足或失败。
- 代理结束后从 `running` 移除，保留 `reserved`。尚未核验的任务会出现在 `awaiting_review`，不会再次派发，也不会解锁下游。即使仍可派发其他任务，主代理也要检查这份待验清单。
- 默认模式下，只剩最后一项独立工作且没有新代号时，`awaiting_primary` 提示先收齐并复核在途结果，再由主代理处理最后一项。指定每项都由子代理执行时不会这样接手。
- `primary` 由主代理完成指定任务。`review` 核验结果或确认派发状态。`wait` 等待任务或可用名额变化。`blocked` 先处理失败。`complete` 表示各任务已核验，仍需完成整体检查。
- 遇到重名或派发被拒，停止继续使用旧计划，重新核对活动列表。确认代理已停止或请求已明确被拒后才标记 `failed`。这会释放读占用，保留可能残留改动的写入范围。同一代理补做时沿用原身份。若需替换，先用含失败记录的快照规划一次。检查残留改动后，把新返回的 `reserved` 原样保留，从 `failed` 移除待重试项再规划。
- 输入不完整、循环依赖、代号不足等错误返回退出码 `2`，不输出部分派发结果。脚本不保存状态，每次重新规划都需要最新会话快照。

### 任务中途变更怎么办

正在修改 `src/` 的代理即使从活动列表消失，也可能尚未交回结果。若下一轮把它的写入范围改成 `docs/`，读取 `src/` 的任务就有可能过早启动。保留 `task_state` 后，规划器会识别已派任务的范围变化，也会拦住把旧版验收摘要套在新任务上的操作。

- 排队且从未派发的任务可以增补、细化或重新排序。已经规划但确认没有发出的提案可用 `unsent` 释放。
- 已发出的任务要先按原始范围收尾。确认失败后，先提交 `failed`，确认停止并检查残留写入，再解除失败状态并按新范围重排。
- 已验收任务的目标或输入改变时，重新核对受影响的下游。结清旧计划后用新计划处理变更，并把已用路径带入 `agents`。不能通过丢弃状态来绕开仍在执行的工作。

普通任务首次通过时，`verified` 里可以直接填简短的交付摘要。跟踪到同一任务有多次尝试后，即使由同一位代理重试，也要核实回复属于哪次尝试。例如 `task_state.engine` 中的执行者是 `turing`，且已确认这是第二次尝试的回复，可以用以下写法。旧回复不能替换编号后重新提交。

```json
{
  "verified": {
    "engine": {"summary": "重放同一操作不再重复写入。", "worker": "turing", "attempt": 2}
  }
}
```

旧调用省略 `task_state` 仍可续排已有进度，输出会标记 `legacy_task_snapshot`。新生成的记录只能保护此后轮次。指纹用来发现计划变化，无法证明工作实际上完成，也不会监视工作区文件内容。

## 6. 怎样选择科学家和研究方法

在 [画像库](references/scientists.json) 中，每位科学家的 `field`、`achievement` 和 `source` 记录历史依据。`personality` 是对研究风格的提炼。`tags`、`method` 和 `check` 表示今天的应用建议。历史出处解释方法的由来，判断当前任务结果仍需真实证据。

```sh
python3 -B scripts/plan_dispatch.py --profile newton
python3 -B scripts/plan_dispatch.py --methods
python3 -B scripts/plan_dispatch.py --methods event-integrity
```

第一条查看某位科学家的档案，第二条按核验问题浏览方法 ID，第三条按专题比较具体方法。主代理选择能区分不同解释的最少几项，无需填满空位。

| 需要判断的问题 | 可以组合的研究方法 | 如何对照证据 |
| --- | --- | --- |
| 重试后是否每个事件都生效一次 | [牛顿](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/newtons-third-law-action-reaction/)逐键配对、[图灵](https://plato.stanford.edu/entries/turing-machine/)追踪状态、[海森堡](https://history.aip.org/exhibits/heisenberg/breakthrough.html)核对可观测量 | 把接收、状态变化、最终提交分列，防止多一笔和少一笔相互抵消 |
| 性能改善是否真实 | [伽利略](https://catalogue.museogalileo.it/object/ModelInclinedPlane.html)比较增长规律、[卡文迪许](https://www.nist.gov/how-do-you-measure-it/how-do-you-measure-strength-gravity)估计噪声、[卢瑟福](https://history.aip.org/exhibits/rutherford/sections/alpha-particles-atom.html)检查尾部 | 检查规模改变、测试顺序和少量慢请求能否解释均值变化 |
| 容量估计是否可信 | [费米](https://www.grc.nasa.gov/www/k-12/Numbers/Math/Mathematical_Thinking/fermis_piano_tuner.htm)估数量级、[麦克斯韦](https://mathshistory.st-andrews.ac.uk/Biographies/Maxwell/)独立推导、[高斯](https://mathshistory.st-andrews.ac.uk/Biographies/Gauss/)留出预测 | 比较独立估计和未用于拟合的时段，找出最敏感的假设 |
| 跨服务时序为何异常 | [爱因斯坦](https://www.fourmilab.ch/etexts/einstein/specrel/www/)核对时钟、[特斯拉](https://tesla-museum.org/en/qr-en/exhibit-045/)分析相位、[法拉第](https://www.rigb.org/explore-science/explore/collection/michael-faradays-ring-coil-apparatus)观察切换瞬间 | 区分时钟偏移、周期重叠与重复触发 |
| 改版前后行为是否等价 | [薛定谔](https://mathshistory.st-andrews.ac.uk/Biographies/Schrodinger/)差分重放、[洛伦兹](https://mathshistory.st-andrews.ac.uk/Biographies/Lorentz/)校验坐标变换、[莱布尼茨](https://historyofinformation.com/detail.php?id=395)检查编码 | 找到最早分歧，再确认是否仅源于单位、精度或编码 |
| 报表数字为什么变了 | [黎曼](https://mathshistory.st-andrews.ac.uk/Biographies/Riemann/)重分区间、[普朗克](https://mathshistory.st-andrews.ac.uk/Biographies/Planck/)检查离散边界、[居里](https://history.aip.org/exhibits/curie/resbr2.htm)隔离差异 | 对照明细、权重、舍入顺序及残余差额 |
| 失败后能否恢复 | [欧拉](https://scholarlycommons.pacific.edu/euler-works/53/)追查路径、[玻尔](https://plato.stanford.edu/entries/bohr-correspondence/)列出允许转换、[狄拉克](https://home.cern/science/physics/antimatter/)追问缺失的对应过程 | 检查路径可达性、条件能否同时成立、补偿是否生效 |
| 看似理所当然的规则是否可靠 | [杨振宁](https://www.nist.gov/pml/fall-parity/parity-whats-not-conserved)检验对称性、[费曼](https://www.nasa.gov/history/rogersrep/v2appf.htm)追问风险估计依据 | 对照成对输入和原始观测，分清有意差异与规则例外 |

**普通任务怎样排批**　先排除依赖未核验、资源仍被占用的工作。若就绪任务有冲突且不超过 12 项，规划器搜索兼容组合，依次比较可并发数量、能解锁的后续链长和精确专长匹配数。更大的冲突图先逐项挑选兼容任务。若还有空位，就在有限的搜索范围里尝试调整任务组合来补位。只有能增加并发数量、保住原有依赖优先级且精确专长匹配数不减少时，才采用新组合。对大队列不承诺用满所有理论可用席位。无冲突时，同等优先的任务尽量让更多不同专长进入本批。条件相同、竞争有限席位的同专长任务随机决定顺序。

**选人怎样保留专家**　先尽可能满足本批专长，再考虑因名额不足而排队的任务，最后考虑尚在等待依赖或文件释放的任务。后一层只能在不减少前面各层匹配数的前提下调整人选。两项相同的需求按两项计算。

比如一项生命周期检查完成后，才能分别验证上下界。前置检查适合玻尔或狄拉克，两项边界检查都适合玻尔和普朗克。现在选狄拉克，之后两项就都有对应专家。规划器只为本批真正分配的代号建立绑定。后续任务仍可修改或撤销，重新规划时以最新的实际进度为准。这种预判不能保证动态队列的最终人选或完工时间。

条件相同时，显式指定的专长优先于推断出的专长，同等匹配仍随机选择。未命中时 `basis` 为 `null`，不附加无关研究风格。若整份画像库中某个标签只对应一种方法，例如 `state-machines`，替补仍可使用该方法。`fallback_method` 单列原方法和出处。遇到 `performance` 这类对应多种方法的标签，替补不会擅自选择。定制的 `focus` 和用户指定的范围仍优先。专业职责写进 `message`，小写代号直接用作 `task_name`。

### 四个问题，四种容易漏掉的反例

以下为[虚构发布样例](references/example-release.json)中的独立小题。脚本能在没有手填专长的情况下安排四项工作。历史资料说明每种方法的来历，算例可以直接复算。

| 问题 | 方法来源 | 能发现什么 |
| --- | --- | --- |
| 灰度带来了多大提升？ | [斯诺比较同一地区的不同供水人群](https://epi-snow.ph.ucla.edu/Stream1_introduction_d13.html) | 灰度组升 5 个百分点，同期对照组升 7 个百分点。变化之差为 −2 个百分点，缺少可比性证据时无法归因给发布 |
| 8 个工作者能否提速 4 倍？ | [阿姆达尔分析串行工作的限制](https://www.cs.cmu.edu/~18742/papers/Amdahl1967.pdf) | 100 毫秒中有 40 毫秒固定串行，理想均分也要 40 + 60 ÷ 8 = 47.5 毫秒，无法达到 25 毫秒 |
| 配置明明是零，为什么没生效？ | [霍珀与早期编译系统](https://president.yale.edu/biography-grace-murray-hopper) | 声明、产物和读取值都是 0，求值时 Python 的 `or 3` 才把显式零当成缺省 |
| 能否精简成更短的复现？ | [泽勒与希尔德布兰特的输入缩减研究](https://doi.org/10.1109/32.988498) | 八步可缩成“提交、丢失确认、重试”。只留下“重试”也会报错，但那是参数错误，不能复现重复写入 |

```sh
python3 -B scripts/plan_dispatch.py references/example-release.json
```

### 一条命题，几种独立检验

使用 [示例快照](references/example-investigation.json) 的 `investigation` 字段代替 `tasks`。填写共同的 `claim`、`reads`、必要的范围说明 `scope`，并在 `checks` 里选择至少两个不同方法 ID。普通专题标签用于查找方法。这里需要具体的 ID，例如 `paired-records` 和 `state-trace`。该模式只能生成只读任务。

共同核验按 `checks` 声明的优先顺序排批。用 `investigation.focus` 为具体方法指定工程问题，可以细化 `question`、`method`、`evidence`、`challenge`，不能添加写权限或覆盖史料归属。每种方法的 `limit` 标明结论边界，`complement` 指向一种能提供不同证据的方法。

例如，[中断恢复审查](references/example-dispatch-review.json) 让三位核验者分别检查依赖能否解锁、文件占用何时释放，以及另一条分支的名字是否会被误用。可在本地预览。

```sh
python3 -B scripts/plan_dispatch.py references/example-dispatch-review.json
```

只有在宿主明示支持且任务消息包含完整边界时，才在 `investigation` 内设 `"fork_turns": "none"`，让代理从独立上下文开始。默认沿用宿主设置。规划器不会把同伴的结论写进其他核验消息。无法使用首选代号时，替补仍执行原定方法。

**示例结论**　`evt-a` 在 seq 4 提交一笔。对于 `evt-b`，seq 6 的 L502 和重试后 seq 10 的 L503 是两笔不同入账。`evt-c` 在 seq 8 报告完成，但在这份完整的样例账本中没有入账。三条终态记录和三笔总入账掩盖了两个问题。仅凭这份样例无法判定具体的代码根因。逐键配对借鉴了牛顿研究相互作用的思路，每个事件应入账一次的要求来自待核验的业务命题。

**只知道总数时该查什么？** 假设仅把 seq 6 的入账改归 `evt-c`，三条完成报告和三个入账编号都不变，各事件的入账次数却从 1、2、0 变成 1、1、1。两种情况都符合汇总数字。主代理会优先查每笔入账与事件的对应关系。只有汇总表时，就应说明还不能逐笔确认。这个假设不改动样例原件。

### 多项条件必须同时满足

“每个事件都报告完成，而且恰好入账一次”包含两项独立要求。在同一份样例中，第一项成立，第二项有反例。两份结论可以同时为真，整体要求未满足。

使用 [多条件示例](references/example-criteria.json) 中的 `investigation.criteria` 代替顶层的 `investigation.checks`。每项需要不同的小写 `id`、可单独判断的 `claim` 和至少一种方法组成的 `checks`。先按条件顺序各取第一种方法，再取各自的第二种，以此类推。每种方法在同一轮核验中只对应一项条件。各项共用同一材料版本，条件间的备选关系或不同材料应另行处理。

每位执行者只对自己收到的条件给出判断。`assessment.criteria` 保存分项结果。未收齐前整体为 `pending`。收齐后，任一条件有无争议的反例，整体即为 `counterexample`。否则依次检查同一条件内的冲突、证据不足和全部支持。其他条件中仍有争议的地方要单独说明。分项核验从首轮起保留 `review_state` 和 `reserved`，并记录真实执行者。

```sh
python3 -B scripts/plan_dispatch.py references/example-criteria.json
```

### 跨轮核验与失败恢复

1. 开始核验时，在 `investigation.evidence_version` 标明本次输入的实际版本，例如代码提交号、不可变的数据快照编号，或包含未提交修改的文件版本。脚本不会读取业务文件来推断版本。
2. 保存输出的 `review_state` 和 `reserved`，下次与相同的命题、范围、材料和方法一起传回。先核对原生路径和实际结果。报告在待验期间由 `awaiting_review` 持有，不能因代理消失而重派。
3. 按方法 ID 将已核验的报告放入 `verified`，附上真实 `worker` 及对应 `review_state.checks[方法 ID].attempt`。首次尝试的编号默认为 1，重试务必传入新编号。只有规划器明确给出的 `primary_check` 才能填 `primary`。原报告及归属必须保留，不得静默改写。
4. 失败时先用 `failed` 结清该次尝试，再决定原代理补做、换人或由主代理接手。重试后不能接受迟到的旧报告。换命题、范围、方法要求或材料版本时，清空旧报告并开启新核验，把已使用路径列入 `agents`。

以下为写入 `verified` 的单条示例。

```json
{
  "paired-records": {
    "verdict": "refutes",
    "evidence": "seq 1–11 按事件去重后，evt-a、evt-b、evt-c 分别有 1、2、0 笔提交。",
    "evidence_refs": ["seq:1", "seq:2", "seq:3", "seq:4", "seq:6", "seq:10"],
    "challenge": "总计 3 笔，但 evt-b 的多记和 evt-c 的漏记相抵。账本完整性是这一结论的前提。",
    "worker": "newton",
    "attempt": 1
  }
}
```

`action` 表示工作进度。`assessment.status` 表示证据对命题的支持程度。比如 `complete` 和 `counterexample` 可以同时出现。程序只整理主代理确认过的证据，不替主代理判定报告是否属实。

| 状态 | 处理方式 |
| --- | --- |
| `pending` | 核验尚未收齐，先处理未返回、待复核或失败的任务。 |
| `conflict` | 同一条件同时有 `supports` 和 `refutes`。统一对象、口径与窗口，复现最小反例，禁止投票决定。 |
| `counterexample` | 至少一项必要条件有反例，且该项没有支持报告。说明具体被推翻的部分和证据。 |
| `inconclusive` | 没有反例，但至少一项证据不足。列出能区分剩余解释的最小补充观测。 |
| `supported_in_scope` | 所有核验均为 `supports`。只报告给定范围内的支持证据和局限。 |

`assessment.checks` 分开列出方法来源和实际报告。`assessment.distinct_evidence_texts` 统计忽略大小写和空白差异后的证据文本数。多份报告引用同一份原始材料可以合理，但重复文字不能证明独立性。请检查 `warnings` 中的 `duplicate_evidence` 和 `same_challenge`。

如果同一观测可能被多次引用，主代理可在核对原文后给报告附上 `evidence_refs`。标识具体观测，比如 `seq:6`。同一笔记录出现在报表和日志副本里，沿用同一标识。使用不含敏感信息、大小写一致的短标识，无法追溯时省略该字段。`assessment.evidence_map` 汇总已标记的不同观测数、被多项检查共用的观测和未标记报告。两份报告的整组标识相同会提示 `same_evidence_refs`。记录标识不同也不能自动证明来源相互独立。

报告收齐后，`assessment.cross_review` 会为**每项有争议的条件**各选一对报告，列出两个方向的复核问题。先处理对同一观测给出相反解释的报告，再考虑互补方法。提出反例的一方检查例子是否符合范围、有无合法例外。支持命题的一方重放同一个例子，指出原检验能否捕获它。

例如，“是否报告完成”和“是否恰好入账一次”各有分歧时，会分别给出两组问题。即使另一项条件已经有确凿反例，这些分歧仍会保留。没有冲突的条件如有同源观测或重复措辞，也可给出一组建议，排在争议之后。每项最多一组，单一命题仍最多一组。主代理核对每项争议并单独记录结论。建议本身不会创建代理。

**兼容与可信范围**　旧版未提供证据版本的快照仍可使用，会提示 `evidence_version_unset`。旧报告缺少连续核验记录时会提示 `legacy_snapshot`。若只剩已耗用的代号，无法恢复报告归属，全体支持也会降为 `inconclusive`。旧版不能用裸 `primary` 代替接手记录。核验状态依靠主代理保留，指纹只能帮助识别误用与变更，无法独立证明来源真实性或发现没有更新版本号的文件变化。

### 维护画像

`check.cues` 是可选的现代应用短语。优先选能区分交付物的中英文表达，例如“尾延迟”和 “tail latency”。用 `…` 表示在同一分句内按顺序出现的文字片段，例如“时间戳…先后”。短语按字面匹配，不执行正则表达式。保留不含短语的旧画像，仍可用原有标签和方法编号选取。

先从原始著作、大学档案或科学机构资料核对人物、贡献与合作关系，再提炼可迁移的方法。每条 `work` 中的 `check` 需要全库唯一的 `id`、可回答的 `question`、具体交付物 `evidence` 和检验反例的 `challenge`。`requires` 说明适用条件。`artifacts` 可列出能独立命名交付物的短语，须来自本方法的 `cues`，不能含省略号。`id` 同时列入本条 `tags`。共享专题标签可以重复，方法 ID 不可重复。新增方法应能得到不同的证据或识别不同的错误。检查器仅校验结构，史实对应关系仍需逐条核对。旧版无 `check` 记录仍可参与普通派发。

## 7. 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 找不到 skill | 确认安装文件夹内直接包含 `SKILL.md`，检查客户端实际发现路径、技能是否禁用，重启后新建会话。 |
| 默认没有自动触发 | 设计如此：`agents/openai.yaml` 中 `allow_implicit_invocation: false`，请显式调用。 |
| 有子代理却不能命名 | 按第 3 节检查当前 `spawn_agent` 是否有 `task_name`。缺少时停止派发，换用支持该参数的客户端或会话。 |
| Python 找不到 | 安装 Python 3.11+；Windows 可用 `py -3`，macOS/Linux 常用 `python3`。 |
| 名称生成失败 | 名称池共有 27 个代号，派发前保留已用代号。独立使用 `pick_names.py` 时可重复传入 `--exclude NAME`。耗尽时停止并报告。 |
| 并发不足 | 减少并行数量或分波次执行，遵守宿主真实并发限制。 |

## 开发验证

在仓库根目录用 Python 3.11+ 运行完整测试。低版本解释器会跳过环境检查测试。若 macOS 的默认 Python 版本过低，可将下面的 `python` 替换为第 3 节中的内置解释器路径。

```sh
python -m unittest discover -s tests -v
```

测试覆盖显式调用、候选池与随机抽样、短句与交付物匹配、画像来源、排批与文件冲突、换人重试、跨轮范围变更、同源观测、多条件验收、CLI 诊断和错误脱敏。GitHub Actions 配置了 Windows、macOS、Linux 上的 Python 3.11 和 3.13 测试。CI 不启动模型会话，第 4 节需单独验收。

仓库根目录就是 skill 根目录；`agents/openai.yaml` 是技能显示元数据，不是 `[agents]` 配置，也不能注册原生工具。

2026-12-28 在 macOS 26.6、Apple Silicon 上做了两轮不同范围的检查。

- 环境检查基线覆盖 Codex CLI 0.180.0 和桌面内置 0.180.0-alpha.5.1。两者在 `multi_agent_v2` 关闭时均通过静态检查。用临时用户目录对照原生 `skills/list`，两版各 18 组配置的启用状态均与检查器一致。
- 派发验收实际并行启动了 `feynman`、`curie` 和 `turing`，三者均返回只读结果。针对验收发现的待核验任务、失败后释放读取范围、同等需求争用专长等问题，修正后用本地快照回放和自动化测试复核。侧边栏文字尚未单独验收。

2026-12-29 的虚构事件核验中，宿主拒绝了活动列表中未显示的旧路径 `/root/turing`。重排后，`newton`、`yang`、`faraday` 分别返回逐键差额、重试轨迹和观测边界。主代理按原始 CSV 核实了反例。此后增加了历史路径排除指引和 `unsent` 处理，后者已通过本地回放。另用 8 个空位、9 项任务做离线测试，确认先规划 8 项、释放名额后补入第 9 项。实际并发上限由当前宿主决定。
