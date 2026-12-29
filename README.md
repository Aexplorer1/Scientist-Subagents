# Scientist Subagents

把科学家的研究方法用在 Codex 子代理分工里。23 个代号对应 27 种有史料依据的核验方法。主代理可以拆分独立的交付物，也可以让不同代理检验同一个判断。每一种方法都会给出**要问的问题、应交回的证据，以及可能推翻结论的反例**。

例如，收到 3 个事件，账本也有 3 笔入账，能否确认每个事件都入账一次？在本仓库里可以直接试用下面的只读请求。

```text
$dispatch-scientist-subagents
使用 references/example-investigation.json 中的命题和样例口径，
让三个只读代理分别逐事件对账、追踪重试状态、核对观测盲区。
只读 references/example-events.csv。主代理复核原始记录，指出能证明和不能证明的结论。
```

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
| `free_slots`、`agents` | 前者是当前剩余的子代理名额。后者合并 `list_agents` 的当前条目与本线程已知的历史路径。历史路径只传名称，用于排除重名，不额外扣减空位。 |
| `parent_path` | 当前主代理的完整路径，默认 `/root`。嵌套任务应填写实际父路径，例如 `/root/team`。 |
| `tasks` | 完整任务列表。每项写明 `id`、`role`、`objective`、`reads`、`deliverable`、`verify`。无文件输入时用 `reads: []` 加文字 `scope`。 |
| `writes`、`needs`、`specialty` | 任务可选字段，分别表示独占写入范围、依赖任务 ID 列表和一个最匹配的专长标签。省略 `writes` 默认只读。 |
| `constraints` | 可写在全局或单个任务中。按会话要求写明限制和结果回传方式。 |
| `running`、`failed`、`verified` | 前两项把任务 ID 映射到代理路径。最后一项保存主代理核验过的交付摘要，派发消息只列出直接依赖的摘要。宿主仍可能传入其他会话上下文。 |
| `unsent` | 仅列出本轮已规划但确定从未调用原生工具的任务 ID，重新规划时传一次。已经尝试、状态不明、已知占用的名称一律保留。 |
| `reserved` | 首轮可省略。后续原样传回上次输出的完整对象。每个代号对应一项尚未核验的任务 ID 或 `null`。两者都不会再被抽中。 |
| `review_state` | 仅用于共同命题核验。首轮省略，之后与 `reserved` 一起原样传回，保存命题范围、执行者、尝试次数和已核验报告的指纹。 |

同一路径可以并发读取。涉及写入时，文件、目录及其子路径会互相排斥。路径按工作区相对位置比较，统一大小写与分隔符，不展开通配符。符号链接、数据库、端口等共享资源由主代理识别并串行安排。

例子中，如果 `/root/turing` 的提案确定没有发出，刷新列表却出现了 `/root/other/turing`，可传入对应任务的 `unsent`。规划器会解除任务与写入范围的绑定，保留 `turing: null` 防止重名。若已看到目标路径本身、其子路径，或者无法确认是否发出，则应先核对宿主状态。

### 读懂计划

- `dispatch` 时，主代理只把每项 `assignments[].spawn_agent` 传给原生工具。调用成功后记录实际任务路径。`deferred` 会标注等待依赖、文件占用、名额不足或失败。
- 代理结束后从 `running` 移除，保留 `reserved`。尚未核验的任务会出现在 `awaiting_review`，不会再次派发，也不会解锁下游。即使仍可派发其他任务，主代理也要检查这份待验清单。
- `primary` 由主代理完成指定任务。`review` 核验结果或确认派发状态。`wait` 等待任务或可用名额变化。`blocked` 先处理失败。`complete` 表示各任务已核验，仍需完成整体检查。
- 遇到重名或派发被拒，停止继续使用旧计划，重新核对活动列表。确认代理已停止或请求已明确被拒后才标记 `failed`。这会释放读占用，保留可能残留改动的写入范围。同一代理补做时沿用原身份。若需替换，先用含失败记录的快照规划一次。检查残留改动后，把新返回的 `reserved` 原样保留，从 `failed` 移除待重试项再规划。
- 输入不完整、循环依赖、代号不足等错误返回退出码 `2`，不输出部分派发结果。脚本不保存状态，每次重新规划都需要最新会话快照。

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

**普通任务怎样排批**　先排除依赖未核验、资源仍被占用的工作。若就绪任务有冲突且不超过 12 项，规划器搜索兼容组合，依次比较可并发数量、能解锁的后续链长和精确专长匹配数。更大的冲突图会在每选一项后重算剩余冲突，控制规划开销，不承诺全局最优。无冲突时，同等优先的任务尽量让更多不同专长进入本批。条件相同、竞争有限席位的同专长任务随机决定顺序。

**选人怎样保留专家**　先在不占用排队任务唯一专家的情况下尽量匹配，再让这些专家加入补足本批命中数，最后随机分配剩余代号。优先保留因名额不足而排队的任务所需的唯一专家，必要时仍可用其补足本批。其余同等候选随机选择。未命中时 `basis` 为 `null`，不附加无关研究风格。专业职责始终写进 `message`，小写代号直接用作 `task_name`。

### 一条命题，几种独立检验

使用 [示例快照](references/example-investigation.json) 的 `investigation` 字段代替 `tasks`。填写共同的 `claim`、`reads`、必要的范围说明 `scope`，并在 `checks` 里选择至少两个不同方法 ID。普通专题标签用于查找方法。这里需要具体的 ID，例如 `paired-records` 和 `state-trace`。该模式只能生成只读任务。

共同核验按 `checks` 声明的优先顺序排批。用 `investigation.focus` 为具体方法指定工程问题，可以细化 `question`、`method`、`evidence`、`challenge`，不能添加写权限或覆盖史料归属。每种方法的 `limit` 标明结论边界，`complement` 指向一种能提供不同证据的方法。

例如，[中断恢复审查](references/example-dispatch-review.json) 让三位核验者分别检查依赖能否解锁、文件占用何时释放，以及另一条分支的名字是否会被误用。可在本地预览。

```sh
python3 -B scripts/plan_dispatch.py references/example-dispatch-review.json
```

只有在宿主明示支持且任务消息包含完整边界时，才在 `investigation` 内设 `"fork_turns": "none"`，让代理从独立上下文开始。默认沿用宿主设置。规划器不会把同伴的结论写进其他核验消息。无法使用首选代号时，替补仍执行原定方法。

**示例结论**　`evt-a` 在 seq 4 提交一笔。对于 `evt-b`，seq 6 的 L502 和重试后 seq 10 的 L503 是两笔不同入账。`evt-c` 在 seq 8 报告完成，但在这份完整的样例账本中没有入账。三条终态记录和三笔总入账掩盖了两个问题。仅凭这份样例无法判定具体的代码根因。逐键配对借鉴了牛顿研究相互作用的思路，每个事件应入账一次的要求来自待核验的业务命题。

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
| `conflict` | 同时有 `supports` 和 `refutes`。统一对象、口径与窗口，复现最小反例，禁止投票决定。 |
| `counterexample` | 至少一个 `refutes` 且没有支持报告。说明具体被推翻的部分和证据。 |
| `inconclusive` | 没有反例，但至少一项证据不足。列出能区分剩余解释的最小补充观测。 |
| `supported_in_scope` | 所有核验均为 `supports`。只报告给定范围内的支持证据和局限。 |

`assessment.checks` 分开列出方法来源和实际报告。`assessment.distinct_evidence_texts` 统计忽略大小写和空白差异后的证据文本数。多份报告引用同一份原始材料可以合理，但重复文字不能证明独立性。请检查 `warnings` 中的 `duplicate_evidence` 和 `same_challenge`。

独立报告收齐后，遇到冲突或重复证据时，`assessment.cross_review` 最多给出一对互查建议，优先选取已经参与的互补方法。主代理复现最小反例或向实际执行者提出定向疑问，单独记录复核结论。建议本身不调用原生工具，也不会额外创建代理。

**兼容与可信范围**　旧版未提供证据版本的快照仍可使用，会提示 `evidence_version_unset`。旧报告缺少连续核验记录时会提示 `legacy_snapshot`。若只剩已耗用的代号，无法恢复报告归属，全体支持也会降为 `inconclusive`。旧版不能用裸 `primary` 代替接手记录。核验状态依靠主代理保留，指纹只能帮助识别误用与变更，无法独立证明来源真实性或发现没有更新版本号的文件变化。

### 维护画像

先从原始著作、大学档案或科学机构资料核对人物、贡献与合作关系，再提炼可迁移的方法。每条 `work` 中的 `check` 需要全库唯一的 `id`、可回答的 `question`、具体交付物 `evidence` 和检验反例的 `challenge`。`id` 同时列入本条 `tags`。共享专题标签可以重复，方法 ID 不可重复。新增方法应能得到不同的证据或识别不同的错误。检查器仅校验结构，史实对应关系仍需逐条核对。旧版无 `check` 记录仍可参与普通派发。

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

2026-12-29 的虚构事件核验中，宿主拒绝了活动列表中未显示的旧路径 `/root/turing`。重排后，`newton`、`yang`、`faraday` 分别返回逐键差额、重试轨迹和观测边界。主代理按原始 CSV 核实了反例。此后增加了历史路径排除指引和 `unsent` 处理，后者已通过本地回放。另用 8 个空位、9 项任务做离线测试，确认先规划 8 项、释放名额后补入第 9 项。实际并发上限由当前宿主决定。
