# topics · 源码文档专题


本目录存放源码文档库的**专题文档**（跨层深度内容），与 `docs/sourceReader/` 的分层导航（01–07 篇）配套使用。

| 专题 | 主题 | 从哪读起 |
|---|---|---|
| [消息驱动专题.md](消息驱动专题.md) | Message 判别联合、两级 inbox、send/followup/steer/inject、systemPrompt section 注册表、流式组装、跨层搬运、inbox 持久化 | 想懂「一切皆消息」从这进 |
| [插件管理专题.md](插件管理专题.md) | 插件两种形态、Loader 挂载与 effect 生命周期、PluginManager 改动事务、bundle 平台/版本门禁、官方目录与本地注册表、写新插件清单 | 想加/改插件从这进 |
| [工具系统专题.md](工具系统专题.md) | ToolStep 声明快照、ToolExecutionPipeline 管线（pre/post-execute 水瀑、并发裁决、取消分类）、ToolsService 作用域图、PTC 程序内调度器、错误归一 | 想懂工具从被点名到结果回填从这进 |
| [LLM服务与适配器专题.md](LLM服务与适配器专题.md) | LlmRuntime 路由、LlmAdapter 适配器边界、prepareCall 冻结、stream 流式协议、错误归一（LLM_FAILURE_CODES）、图片/文件/工具投影 | 想懂一次模型调用从路由到流式回传从这进 |
| [数据平面专题.md](数据平面专题.md) | SessionStore 内存日志、表面折叠（foldSurface）、SessionPersistence 接缝、JSONL/SQLite 两个后端、代际迁移、session-query 只读观测 | 想懂一次 `session/event` 从发布到落盘、模型历史怎么折叠从这进 |
| [会话检索与压缩专题.md](会话检索与压缩专题.md) | FTS5 派生索引与增量对账、结构化谓词编译、压缩触发点与阈值、表面替换（`surfaceOp`）、工具调用/结果配对断言、图像卸载 | 想懂「历史怎么被搜出来、上下文怎么被裁下去」从这进 |
| [Shell与文件系统执行能力专题.md](Shell与文件系统执行能力专题.md) | 四接缝分层（shell/fs/subprocess/sandbox）、bash 三态、四沙箱后端与 fail-closed、SSH 远程执行、fs 原子写与 patch 两阶段、LSP/terminal PTY、exec-host | 想懂一条命令从模型到进程、到远端机器从这进 |
| [存储与附件专题.md](存储与附件专题.md) | `Storage` 枢纽与表单挂载、`defineDomain` 加载期校验、域写链与 `unknown-state` 隔离、JSON 两布局与原子发布、SQLite 事务盖章、溢出保首尾与清扫安全边界、附件内容寻址与整批准入 | 想懂「数据落到哪、崩了会怎样、大结果和图片怎么存」从这进 |
| [计划目标与交付物专题.md](计划目标与交付物专题.md) | `schedule` 存储域与迟到就绪、投递回执≠执行完成、`goal` 事件溯源与四态迁移、墙钟钳制、`disarm`/`resume` 的授权边界、工作区 global 单例与归档三道闸门、turn 级 git 快照与变更摘要 | 想懂「定时提醒、长期目标、工作区归档、一次改了什么」从这进 |
| [MCP与连接器专题.md](MCP与连接器专题.md) | `mcp-client` 连接监管与工具桥（`mcp__<server>__<tool>` 命名、能力握手、失败分类重连）、`mcp-manager` 多服务器对账、`mcp-resources`、`cli-account`/`upstream-skills` 与各厂商连接器插件 | 想懂「外部工具怎么接进模型、断了怎么办、账号/CLI 怎么被宿主托管」从这进 |
| [子代理与协作专题.md](子代理与协作专题.md) | `subagent` seam 与 spawn/fork/acp/claude-code/codex/dsh-sdk 后端、委派深度与 agent 命名、父子目录与冷恢复、`tool-subagent*` 控制面、`agent-team` 共享任务板与 `tool-agent-team` | 想懂「一个 Agent 怎么指挥另一些 Agent、它们怎么互相找和传话」从这进 |
| [设置凭证与交互专题.md](设置凭证与交互专题.md) | `settings` 表单投影与 `SETTINGS_CONFLICT` 乐观锁、`credentials` 引用与值分离、`account` 账号授权、`interaction` 审批瀑布与 ask-user、权限预设与动作卡片 | 想懂「配置怎么改、key 从哪来、审批为什么拒绝」从这进 |
| [SDK与ACP专题.md](SDK与ACP专题.md) | `sdk/protocol` 逐行 JSON-RPC 词汇表与 `JsonRpcLineTransport`、`sdk/server` 插件（initialize 补路由、prompt 投递语义、query 原生化、resume 例外、wait 三重静止判据、有序 shutdown）、`sdk/client`（`HarnessClient`/`DeepSeekHarness` 门面、进程拉起与收尸）、`acp` 桥（单 in-flight prompt、停止原因映射、审批/提问反向请求、MCP 挂载） | 想懂「外部程序/编辑器怎么驱动这套 harness」从这进 |
| [工作流编排专题.md](工作流编排专题.md) | `WorkflowEngine` seam、PTC 受限 Node 进程+vm 执行 guest 脚本、`agent/parallel/pipeline` 5 个 JSON 回调、前台/后台两态、三包分工可替换引擎 | 想懂「模型写的 JS 脚本怎么跑、为什么没有 fs/network/timer」从这进 |
| [后台任务专题.md](后台任务专题.md) | `JobRegistry` seam 与 `jobs-local` 进程本地存储、输出环语义、owner 隔离、`job_list/output/kill` 三工具、完成通知投递 | 想懂「长跑工作怎么归属、模型怎么收完成通知」从这进 |
| [Web访问专题.md](Web访问专题.md) | `WebRuntime` 供应商选择规则、DeepSeek Search API vs Messages 原生 search、本机 fetch 策略/限流、HTML→Markdown 截断 | 想懂「web_search/web_fetch 到底走哪个 provider、怎么限流」从这进 |
| [语言服务专题.md](语言服务专题.md) | `ctx.lsp` seam、lsp-stdio stdio provider、四操作归一化、单工作区单实例串行化与崩溃恢复、扩展名路由 | 想懂「模型怎么查定义/引用/实现/悬停」从这进 |
| [计算机使用专题.md](计算机使用专题.md) | 单方法分派 `cua`（25 方法）、原生 helper Unix 域套接字 JSONL 协议、三层权限、`NativeError` 码与取消重命名 | 想懂「模型怎么看并操作桌面」从这进 |
| [浏览器工具专题.md](浏览器工具专题.md) | `BrowserUseRegistry` 独占单槽注册、MCP launch/attach 双模式、SessionResources 独占与 `BROWSER_LOCKED`、四 provider 配置键 | 想懂「模型怎么控浏览器、独占/attach 差在哪」从这进 |
| [Web客户端与UI架构专题.md](Web客户端与UI架构专题.md) | 客户端分层与槽注册、`client/store` 与派生的五个 props 面、`rpcId` 双向协议、Session 事件流与通知发布、样式令牌与响应式 | 想懂「浏览器里的界面是怎么拼出来、数据怎么流进组件」从这进 |
| [技能与文档专题.md](技能与文档专题.md) | 技能根扫描与 `SKILL.md` 解析、`SkillRegistry` 分层候选、`tool-skill` 注入、Office 文档工具族与 Typert 类型投影 | 想懂「技能和文档能力怎么被模型用起来」从这进 |
| [遥测与反馈专题.md](遥测与反馈专题.md) | OTel 导出与匿名身份、宿主环境采集、`ProductTelemetry` 上报点、会话级与消息级反馈写入 | 想懂「运行数据往哪去、反馈怎么落盘」从这进 |

配套导航：[docs/sourceReader/README.md](../sourceReader/README.md) — 分层文档库入口（01–07 篇 + 学习路径）。