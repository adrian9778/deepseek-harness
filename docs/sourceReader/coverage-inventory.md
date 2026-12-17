# 覆盖清单 · sourceReader 全库完整提档

> 覆盖单位 = 能力族（`packages/README.md` 权威分组地图）。每族一行：代码证据、当前文档、处置、状态。
> 现有 7 篇（01-07）+ 2 专题（消息驱动、插件管理）覆盖主干；本次提档把未覆盖族补成独立篇目或归并进专题。

## 既有篇目（7 篇，修订深化）

| 篇 | 主题 | 处置 | 状态 |
|---|---|---|---|
| 01 系统骨架与启动 | profile/bundle 启动、核心包、turn 骨架、错误 | 修订：全路径记法补全、边界与异常补细 | 已完成 |
| 02 一次真实对话 | preStep/step、失败重试、工具批量 | 修订：记法补全、分支与失败表现补细 | 已完成 |
| 03 逐环节拆解 | 请求组装、ToolStep、工具管线、并发 | 修订：记法补全、executionMode 分支补细 | 已完成 |
| 04 会话日志与数据模型 | SessionEvent、surface、持久化、重建 | 修订：记法补全、代际迁移与 zstd 补细 | 已完成 |
| 05 启动与配置 | 五层 patch、bundle 门禁、ESM | 修订：记法补全、补全路径 | 已完成 |
| 06 边界与验证 | 四层验证、快照回放 | 修订：验证命令与证据补细 | 已完成 |
| 07 隐式知识清单 | 25 条隐式约定 | 修订：新增主题引入的新约定并入 | 已完成 |

## 新增篇目（提档补全）

### 00 术语表与源码查找手册（五件套，编号固定最前）

| 件 | 证据 | 处置 |
|---|---|---|
| ① 消歧表 | 同名异义（SessionEvent / ToolStep / Pipeline 等） | 新写，全库检索定义 |
| ② 术语表 | 全库业务词/机制词/配置键/字段名 | 新写，按主题分组 |
| ③ 模块索引表 | `git ls-files packages/` 全列 | 新写，全模块不抽样 |
| ④ 源码查找手册 | 概念→模块→符号映射 | 新写 |
| ⑤ 检索配方 | rg/git/codegraph 实测命令 | 新写，逐条实测 |

### 能力族篇目（未覆盖族，按族新建；每族一主题）

| 族 | 关键包（证据） | 处置 | 状态 |
|---|---|---|---|
| llm | `packages/llm/*`（服务接口 + DeepSeek/Mock/Retry/Replay 适配器） | [LLM服务与适配器专题](../../topics/LLM服务与适配器专题.md) | 已完成 |
| tools | `packages/core/tools/*`（注册表 + 管线 + 原生/PTC 执行） | [工具系统专题](../../topics/工具系统专题.md) | 已完成 |
| shell/fs | `packages/shell/*`、`packages/fs/*`（seam + local + sandbox + ssh + exec-host） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) | 已完成 |
| sandbox | `packages/sandbox/*`（bwrap/Landlock/Seatbelt/ACL） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) §2.5.4 | 已完成 |
| storage | `packages/storage/*`（hub + json/sqlite + domain） | [存储与附件专题](../../topics/存储与附件专题.md) | 已完成 |
| spill | `packages/spill/*`（seam + local + 策略） | [存储与附件专题](../../topics/存储与附件专题.md) §2.5.6–2.5.7 | 已完成 |
| attachment | `packages/attachment/*`（seam + local + 内容寻址） | [存储与附件专题](../../topics/存储与附件专题.md) §2.5.8 | 已完成 |
| session-query | `packages/session-query/*`（SQLite FTS5、语义过滤） | [会话检索与压缩专题](../../topics/会话检索与压缩专题.md) | 已完成 |
| compaction | `packages/compaction/*`（token-meter + basic + 裁剪 + 图像卸载） | [会话检索与压缩专题](../../topics/会话检索与压缩专题.md) | 已完成 |
| subagent | `packages/subagent/*`（fork/spawn/ACP/SDK/ClaudeCode/Codex/OAR） | [子代理与协作专题](../../topics/子代理与协作专题.md) | 已完成 |
| team | `packages/team/*`、`packages/tool-agent-team/*` | [子代理与协作专题](../../topics/子代理与协作专题.md) §1.4、§2.5.6 | 已完成 |
| jobs | `packages/jobs/*`（registry + local + tool） | [后台任务专题](../../topics/后台任务专题.md) | 已完成 |
| workflow | `packages/workflow/*`（seam + PTC 引擎 + tool） | 新篇：工作流编排 | 已完成 → docs/topics/工作流编排专题.md |
| mcp | `packages/mcp/*`（client + manager + resources） | [MCP与连接器专题](../../topics/MCP与连接器专题.md) | 已完成 |
| connector | `packages/connector/*`、`im/*`、`feishu/wecom/dingtalk/notion/linear/tencent-*` | [MCP与连接器专题](../../topics/MCP与连接器专题.md) §2.5.7 | 已完成 |
| sdk | `packages/sdk/*`（JSON-RPC + client/server + 协议） | [SDK与ACP专题](../../topics/SDK与ACP专题.md) | 已完成 |
| acp | `packages/acp/*`（ACP server + profile） | [SDK与ACP专题](../../topics/SDK与ACP专题.md) §6 | 已完成 |
| typert | `packages/typert/*`（generator/loader/protocol/registry） | 新篇：Typert 类型图 | 待办（暂无独立专题，相关内容见 SDK与ACP专题 §6） |
| skill | `packages/skill/*`（provider + local + catalog/loader） | 新篇：技能系统 | 已完成 → [技能与文档专题](../../topics/技能与文档专题.md) |
| document | `packages/document/*`（Office 渲染/转换/重算 + Kit） | 新篇：Office 文档 | 已完成 → [技能与文档专题](../../topics/技能与文档专题.md) §2.5.3–2.5.5 |
| terminal | `packages/terminal/*`（PTY + bash + panel + tool） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) | 已完成 |
| subprocess | `packages/subprocess/*`（seam + local + ssh） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) | 已完成 |
| ssh | `packages/ssh/*`（POSIX 远程 + 文件系统/沙箱/子进程） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) | 已完成 |
| exec-host | `packages/exec-host/*`（provider + local + ssh） | [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) | 已完成 |
| lsp | `packages/lsp/*`（seam + stdio + tool） | 并入 shell/fs 篇 | 已完成 → [Shell与文件系统执行能力专题](../../topics/Shell与文件系统执行能力专题.md) §2.5.3 |
| web | `packages/web/*`（seam + search/fetch providers + tools） | 新篇：Web 访问 | 已完成 → [Web访问专题](../../topics/Web访问专题.md) |
| computer-use | `packages/computer-use/*`、`cua/*` | 新篇：计算机使用 | 已完成 → [计算机使用专题](../../topics/计算机使用专题.md) |
| browser-use | `packages/browser-use/*`、`experimental-browser-use-*` | 新篇：浏览器工具 | 已完成 → [浏览器工具专题](../../topics/浏览器工具专题.md) |
| schedule | `packages/schedule/*`（host-wide 提醒 + 管理） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) | 已完成 |
| goal | `packages/goal/*`（事件溯源同会话目标 + round driver） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) §2.5.1–2.5.2 | 已完成 |
| settings | `packages/settings/*`（seam + file provider + 授权流程） | [设置凭证与交互专题](../../topics/设置凭证与交互专题.md) | 已完成 |
| credentials | `packages/credentials/*`（credential seam + env-over-.env + 授权） | [设置凭证与交互专题](../../topics/设置凭证与交互专题.md) | 已完成 |
| account | `packages/account/*`、`deepseek-account/*`、`deepseek-auth/*` | [设置凭证与交互专题](../../topics/设置凭证与交互专题.md) | 已完成 |
| interaction | `packages/interaction/*`（approval/权限/命令/ask-user） | [设置凭证与交互专题](../../topics/设置凭证与交互专题.md) | 已完成 |
| deliverables | `packages/deliverables/*`（交付物 + 变更记录） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) §2.5.5 | 已完成 |
| workspace | `packages/workspace/*`（实体注册表 + 工作目录 + 变更） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) §2.5.4 | 已完成 |
| guard | `packages/guard/*`（循环卫生守卫 + 超时执行） | 并入主循环/工具篇 | 已覆盖 → [工具系统专题](../../topics/工具系统专题.md) §2.5.6、[03 逐环节拆解](../sourceReader/03-逐环节拆解-管道与执行能力.md) |
| todo | `packages/todo/*`（todo_write 工具 + 提醒） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) §2.1 | 已完成 |
| plan | `packages/plan/*`（计划协作状态） | [计划目标与交付物专题](../../topics/计划目标与交付物专题.md) §2.1 | 已完成 |
| preset | `packages/preset/*`（per-session agent 组合） | 并入启动/配置篇 | 已覆盖 → [05 启动与配置](../sourceReader/05-启动与配置-Profile与Bundle.md) §2.3 |
| bundle | `packages/bundle/*`（installable patch layers） | 已在 05，深化 | 已覆盖 → [05 启动与配置](../sourceReader/05-启动与配置-Profile与Bundle.md) §2.5 |
| telemetry | `packages/telemetry/*`、`otel/*`、`host-product-telemetry-otel/*` | 新篇：遥测 | 已完成 → [遥测与反馈专题](../../topics/遥测与反馈专题.md) |
| identity | `packages/identity/*`、`anonymous-user-id/*` | 并入遥测篇 | 已完成 → [遥测与反馈专题](../../topics/遥测与反馈专题.md) §2.2 |
| feedback | `packages/feedback/*`、`message-feedback/*`、`command-feedback/*` | 新篇：反馈 | 已完成 → [遥测与反馈专题](../../topics/遥测与反馈专题.md) §2.3–2.4 |
| action-cards | `packages/action-cards/*`、`client-ui-action-cards/*` | [设置凭证与交互专题](../../topics/设置凭证与交互专题.md)（interaction/action-cards） | 已完成 |
| session-data | `packages/core/session-data/*`、`session-data-persisted/*` | 已在 04，深化 | 已覆盖 → [04 会话日志与数据模型](../sourceReader/04-会话日志与数据模型-持久化与重建.md) §2.2 |
| session-persistence | `packages/session/session-persistence-*` | 已在 04，深化 | 已覆盖 → [04 会话日志与数据模型](../sourceReader/04-会话日志与数据模型-持久化与重建.md) §2.5 |
| session-projection | `packages/session/session-projection*`、`session-turn-outline`、`session-stats` | 已在 04，深化 | 已覆盖 → [04 会话日志与数据模型](../sourceReader/04-会话日志与数据模型-持久化与重建.md) §2.6 |
| agent-preset | `packages/core/agent-preset/*` | 并入启动/配置篇 | 已覆盖 → [05 启动与配置](../sourceReader/05-启动与配置-Profile与Bundle.md) §2.3 |
| client（Web UI） | `packages/client/*`、`client-ui-*`、`client-web`、`host/*` | 新篇：Web 客户端与 UI 架构 | 已完成 → [Web客户端与UI架构专题](../../topics/Web客户端与UI架构专题.md) |

### 专题（docs/topics/，修订深化）

| 专题 | 主题 | 处置 | 状态 |
|---|---|---|---|
| 消息驱动专题 | Message 词汇、两级 inbox、source、section | 修订：补全消息流、新消息类型 | 已完成 |
| 插件管理专题 | 插件生成/挂载/生命周期、PluginManager | 修订：补全生命周期、注册表、插件页 | 已完成 |

### 专题（docs/topics/，新增）

| 专题 | 主题 | 处置 | 状态 |
|---|---|---|---|
| 工具系统专题 | ToolStep、管线、注册表、并发裁决、超时 | 新增独立专题（从 03 抽出深化） | 已完成 |
| 数据平面专题 | SessionEvent 持久化、代际、投影、检索 | 新增独立专题 | 已完成 |
| LLM服务与适配器专题 | LlmRuntime 路由、适配器边界、prepareCall 冻结、stream 协议、错误归一 | 新增独立专题 | 已完成 |
| 工作流编排专题 | workflow seam/PTC 引擎/工具三包：guest 进程、meta 通道、fatality、上限、前后台两态 | 新增独立专题 | 已完成 |
| 后台任务专题 | jobs seam/jobs-local/tool-jobs 三包：归属、注册三门、输出环、完成通知、teardown | 新增独立专题 | 已完成 |

## 未决清单

- 无（所有族有明确处置）。