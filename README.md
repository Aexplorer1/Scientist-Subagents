# Scientist Subagents

给 Codex 子代理随机分配 `curie`、`newton`、`feynman` 等科学家代号。脚本用 `secrets.SystemRandom().sample()` 抽样，代号与专业领域无关。主代理把代号填入原生 `spawn_agent.task_name`，把职责写入 `message`，最后核验并汇总结果。

这是一个采用 MIT 许可证的本地 Codex skill。根据[官方子代理说明](https://learn.chatgpt.com/docs/agent-configuration/subagents)，本地 Codex 默认支持子代理，用户直接要求或适用的项目、技能指令可以触发派发。**本技能仅在用户明确调用 `$dispatch-scientist-subagents` 时启用。**

## 1. 环境要求与兼容范围

- 已安装并登录 Codex。名称脚本需要 Python **3.10+**，只读环境检查器需要 Python **3.11+** 的标准库 TOML 解析器。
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
请明确使用 --method download，并确认 scripts/ 和 agents/ 子目录完整。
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

## 5. 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 找不到 skill | 确认安装文件夹内直接包含 `SKILL.md`，检查客户端实际发现路径、技能是否禁用，重启后新建会话。 |
| 默认没有自动触发 | 设计如此：`agents/openai.yaml` 中 `allow_implicit_invocation: false`，请显式调用。 |
| 有子代理却不能命名 | 按第 3 节检查当前 `spawn_agent` 是否有 `task_name`。缺少时停止派发，换用支持该参数的客户端或会话。 |
| Python 找不到 | 安装 Python 3.11+；Windows 可用 `py -3`，macOS/Linux 常用 `python3`。 |
| 名称生成失败 | 单次最多可使用 23 个名称；后续波次用重复的 `--exclude NAME` 排除已用代号。名额耗尽时应停止并报告。 |
| 并发不足 | 减少并行数量或分波次执行，遵守宿主真实并发限制。 |

## 开发验证

在仓库根目录用 Python 3.11+ 运行完整测试。低版本解释器会跳过环境检查测试。若 macOS 的默认 Python 版本过低，可将下面的 `python` 替换为第 3 节中的内置解释器路径。

```sh
python -m unittest discover -s tests -v
```

测试覆盖显式调用策略、随机抽样与候选池、跨波次排除、名称耗尽、路径与配置匹配、CLI 诊断和错误脱敏。GitHub Actions 配置了 Windows、macOS、Linux 上的 Python 3.11 和 3.13 测试。CI 不启动模型会话，第 4 节需单独验收。

仓库根目录就是 skill 根目录；`agents/openai.yaml` 是技能显示元数据，不是 `[agents]` 配置，也不能注册原生工具。

兼容性复核（2026-12-28，macOS 26.6，Apple Silicon）覆盖 Codex CLI 0.180.0 和桌面内置 0.180.0-alpha.5.1。两者在 `multi_agent_v2` 关闭时均通过静态检查。用临时用户目录对照原生 `skills/list`，两版各 18 组配置的启用状态均与检查器一致。本次未运行双代理模型任务或验收侧边栏。
