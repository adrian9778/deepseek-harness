# SDK 与 ACP 专题 · 两条对外自动化协议面（stdio JSON-RPC SDK 运行时 与 ACP 编辑器桥）

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）

> 范围：讲透把同一套 harness 暴露给外部程序的**两条协议面**——**SDK 三包**（`packages/sdk/protocol`：方法/通知词汇表与逐行 JSON-RPC 传输；`packages/sdk/server`：把 harness 装成 stdio JSON-RPC 运行时的 cordis 插件；`packages/sdk/client`：进程客户端、进程拉起/收尸、高层门面）与 **ACP 桥**（`packages/acp/acp`：automation-only Agent Client Protocol server，给 Zed 一类编辑器/编排器接入）。**明确不覆盖**：会话事件与持久化本身（见 [`数据平面专题`](./数据平面专题.md)）、子代理生命周期（见 [`子代理与协作专题`](./子代理与协作专题.md)）、MCP 客户端实现（见 [`MCP与连接器专题`](./MCP与连接器专题.md)）、提问/授权业务本身（见 `docs/sourceReader/04`）。

> 读完能回答：`dsh --profile sdk` 起的是什么进程、谁会连它？SDK 和 ACP 都是「把 harness 装成 JSON-RPC 服务」，为什么要两套、各给谁用？`session/prompt` 返回 `messageId` 时模型开始跑了吗？`session/wait` 为什么在 `agent.whenIdle()` 之后还要再查一遍子代理树、还要比对 `session.seq`？同一个会话并发两个 prompt，SDK 和 ACP 各是什么行为？resume 一个子代理会话为什么被拒？ACP 的 `cancelled` 与 `end_turn` 怎么分——hook 中止为什么算 `end_turn`？授权（approval）和用户提问（user question）为什么要走「反向请求」、而且授权永不持久？

---

## 0. 结论速览（30 秒版）

- **两套协议面，服务两类消费者。** SDK（`packages/sdk`）是「自家自动化协议」：一个 harness 进程挂在 stdin/stdout 上，客户端程序（`HarnessClient` 或高层 `DeepSeekHarness`）远程驱动会话——典型消费者是嵌入方、测试、编排脚本。ACP（`packages/acp`）是「行业协议适配」：按 Agent Client Protocol 对外，让已经会说 ACP 的编辑器/agent 编排器（Zed 等）把 DSH 当作一个可选后端 agent。两边共用同一套内核服务（agents/session/llm/attachments），差异全在协议外壳。
- **SDK 服务端是一个 cordis 插件，不是独立服务。** `packages/sdk/server/src/index.ts:apply+0`（插件名 `sdk-jsonrpc-server`）把 `process.stdin/stdout` 接到传输层；客户端默认用 `--profile sdk` 拉起整个 `dsh` 运行时（`packages/sdk/client/src/launch.ts:resolveDshLaunch+0`：profile 默认 `'sdk'`）。
- **prompt 是「投递」不是「完成」。** `HarnessSdkJsonRpcServer.prompt` 只把用户消息 `followup` 进会话并返回 `messageId`；进度与终局靠通知（`session.event`/`session.status`）和显式 `session/wait` 拿。想「一问一答」用客户端门面 `DeepSeekHarness.run`（自动 prompt+订阅+等 idle）。
- **斜杠命令走原生路径，不走 prompt。** `query` 先识别命令（`/compact` `/permission` `/plan` `/goal`），命中则直接调内核；否则回退 prompt。
- **子代理同步靠 `session/wait` 两层：** 先等 `agent.whenIdle()`（主代理无在途 prompt），再比对 `session.seq`（会话事件流已推进到目标点）。简易 `session.status` 只看根代理，不看子代理树。
- **ACP 只暴露 `session/create`、`session/prompt`、`session/resume`、`session/cancel`、`agent/approval`、`agent/question`、`auth/configure`。** `session/get`/`session/list`/`session/export`/`session/delete` 不在 ACP 里——由编辑器侧用它自带的会话存储实现。ACP `initialize` 只探测图片能力，**不挂载插件**，挂载在 `session/create`。
- **反向请求**：授权与提问走 `client.request('agent/approval',…)` / `agent/question`，**服务端发起、客户端回应**；授权永不持久（`approval.allowedOnce`），提问可持久化答案。

---

## 1. 生产视角：两条协议面的入口

### 1.1 SDK 运行时

```mermaid
flowchart TD
  A[外部程序] --> B["HarnessClient.connect()"]
  B --> C[spawn dsh --profile sdk]
  C --> D[sdk-jsonrpc-server 插件]
  D --> E[process.stdin/stdout → JsonRpcLineTransport]
  E --> F[HarnessSdkJsonRpcServer]
  F --> G{方法路由}
  G --> H[session/create → getOrCreateSession]
  G --> I[session/prompt → followup]
  G --> J[session/wait → whenIdle + seq 比对]
  G --> K[session/query → 斜杠命令或 prompt]
  G --> L[session/resume → 仅根会话]
  G --> M[agent/approval + agent/question → 反向请求]
  G --> N[attachments/upload → 会话隔离存储]
  G --> O[auth/configure → 凭证 seam]
```

### 1.2 ACP 编辑器桥

```mermaid
flowchart TD
  A[编辑器] --> B[ACP initialize]
  B --> C[仅探测图片能力]
  C --> D[ACP session/create]
  D --> E[挂载插件 + getOrCreateSession]
  E --> F[ACP session/prompt / resume / cancel]
  F --> G[内核 agents/session/llm]
  G --> H[ACP agent/approval / agent/question]
  H --> I[反向请求 client.request]
  I --> J[编辑器回应]
```

---

## 2. 结构视角：文件表

| 文件 | 行数 | 职责 |
|---|---:|---|
| `packages/sdk/protocol/src/index.ts` | 43 | JSON-RPC 词汇表入口，重导出 types 与 transport |
| `packages/sdk/protocol/src/transport.ts` | 286 | `JsonRpcLineTransport+0`：按行切分的 JSON-RPC 传输 |
| `packages/sdk/protocol/src/types.ts` | 248 | 方法/通知名、错误码、请求与响应类型 |
| `packages/sdk/server/src/index.ts` | 115 | `apply+0` 装配插件，注册 sdk-jsonrpc-server |
| `packages/sdk/server/src/server.ts` | 782 | `HarnessSdkJsonRpcServer` 方法实现与方法路由 |
| `packages/sdk/server/src/query-activity.ts` | 162 | session/query 活动类查询 |
| `packages/sdk/server/src/query-content.ts` | 74 | session/query 内容类查询 |
| `packages/sdk/server/src/query-input.ts` | 27 | session/query 输入参数解析 |
| `packages/sdk/server/src/process-events.ts` | 82 | 进程事件转发 |
| `packages/sdk/server/src/user-questions.ts` | 78 | agent/question 反向请求 |
| `packages/sdk/client/src/index.ts` | 34 | `HarnessClient` 与 `DeepSeekHarness` 导出入口 |
| `packages/sdk/client/src/client.ts` | 665 | `HarnessClient` 连接、请求分发与收尸 |
| `packages/sdk/client/src/api.ts` | 387 | `DeepSeekHarness` 高层门面 |
| `packages/sdk/client/src/launch.ts` | 157 | `resolveDshLaunch+0`：profile 默认 `'sdk'`、argv 组装、cwd 隔离 |
| `packages/sdk/client/src/dispose.ts` | 99 | 关闭与资源释放 |
| `packages/sdk/client/src/types.ts` | 91 | 客户端侧类型 |
| `packages/acp/acp/src/index.ts` | 529 | `apply+0` ACP server 装配、方法路由、反向请求桥 |
| `packages/acp/acp/src/session.ts` | 536 | 会话映射与生命周期、子代理解耦接口 |
| `packages/acp/acp/src/content.ts` | 237 | 内容块编解码 |
| `packages/acp/acp/src/model-control.ts` | 195 | 模型选择与模式切换 |
| `packages/acp/acp/src/mcp.ts` | 143 | MCP server 透传 |
| `packages/acp/acp/src/updates.ts` | 111 | 会话更新事件投影 |
| `packages/acp/acp/src/codec.ts` | 35 | ACP 消息编解码基础 |

---|---|---|

---

## 3. 线上协议与传输

### 3.1 锚点总表

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `packages/sdk/protocol/src/transport.ts:JsonRpcLineTransport+0` | packages/sdk/protocol/src/transport.ts | 145–145 | 逐行 JSON-RPC：`\n` 分帧、宽容 parse、写入即 flush |
| 2 | `packages/sdk/protocol/src/transport.ts:JsonRpcResponseError+0` | packages/sdk/protocol/src/transport.ts | 18–47 | JSON-RPC 错误对象：`code/data`、转 `transport.request` 拒绝 |
| 3 | `packages/sdk/protocol/src/types.ts:InitializeParams+0` | packages/sdk/protocol/src/types.ts | 18–34 | 握手入参：`protocolVersion`、`supportsImages`、`approvalRequests` |
| 4 | `packages/sdk/protocol/src/types.ts:InitializeResult+0` | packages/sdk/protocol/src/types.ts | 65–70 | 握手回执：`protocolVersion`、`sessionCapabilities` |
| 5 | `packages/sdk/protocol/src/types.ts:SdkUserQuestionRequest+0` | packages/sdk/protocol/src/types.ts | 36–45 | 反向上行提问载荷：问题、选项、多选语义 |
| 6 | `packages/sdk/protocol/src/types.ts:SessionPromptParams+0` | packages/sdk/protocol/src/types.ts | 71–80 | session/prompt 入参：`sessionId`、message |
| 7 | `packages/sdk/protocol/src/types.ts:SessionResumeParams+0` | packages/sdk/protocol/src/types.ts | 123–126 | session/resume 入参：`sessionId` |
| 8 | `packages/sdk/protocol/src/types.ts:SessionWaitParams+0` | packages/sdk/protocol/src/types.ts | 131–134 | session/wait 入参：`sessionId`、`lastEventSeq` |
| 9 | `packages/sdk/protocol/src/types.ts:SdkRunStatus+0` | packages/sdk/protocol/src/types.ts | 155–155 | 终局状态联合：`'ok' | 'error'` |
| 10 | `packages/sdk/protocol/src/types.ts:HarnessSdkNotificationMap+0` | packages/sdk/protocol/src/types.ts | 200–215 | 服务端→客户端通知通道：`session.event`/`session.status`/`session.closed` |
| 11 | `packages/sdk/protocol/src/types.ts:HarnessSdkRequestMap+0` | packages/sdk/protocol/src/types.ts | 216–245 | 客户端→服务端方法映射表（11 个方法） |
| 12 | `packages/sdk/protocol/src/types.ts:HarnessSdkClientRequestMap+0` | packages/sdk/protocol/src/types.ts | 246–262 | 服务端→客户端反向请求映射（approval/question） |
| 13 | `packages/sdk/server/src/index.ts:name+0` | packages/sdk/server/src/index.ts | 22–22 | 插件名 `sdk-jsonrpc-server` |
| 14 | `packages/sdk/server/src/index.ts:Config+0` | packages/sdk/server/src/index.ts | 41–50 | 配置 schema：`maxTokensAsSuccess`、`startupWaitMs` 等 |
| 15 | `packages/sdk/server/src/index.ts:apply+0` | packages/sdk/server/src/index.ts | 52–55 | 插件体：解析默认值、接管进程退出、启动 server |
| 16 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer+0` | packages/sdk/server/src/server.ts | 144–782 | 服务端主类：方法路由、状态、附件、反向请求 |
| 17 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer+21` | packages/sdk/server/src/server.ts | 165–165 | `approvalRequests` 字段：许可转发开关，构造器内 `ctx.on('approval/request')` 中间件（182–196 行）反向请求 `transport.request('approval/request')` |
| 18 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.prompt+0` | packages/sdk/server/src/server.ts | 363–392 | `followup` 投递、返回 `messageId`、不等待终局 |
| 19 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.query+0` | packages/sdk/server/src/server.ts | 393–448 | 先识别斜杠命令（`/compact` `/permission` `/plan` `/goal`），命中直调内核、否则回退 prompt |
| 20 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.resume+0` | packages/sdk/server/src/server.ts | 449–476 | 仅根会话、子代理会话拒绝 |
| 21 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.wait+0` | packages/sdk/server/src/server.ts | 477–525 | 先 `agent.whenIdle()` 再比对 `session.seq`、子代理同步靠两层 |
| 22 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.performShutdown+0` | packages/sdk/server/src/server.ts | 596–660 | 关闭会话、`session.closed`、dispose、client 端同步收尸 |
| 23 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.getOrCreateSession+0` | packages/sdk/server/src/server.ts | 706–725 | `sessionId` 复用或建、cwd 校验 |
| 24 | `packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.createSession+0` | packages/sdk/server/src/server.ts | 726–760 | 建会话、挂载、`session.created` 通知 |
| 25 | `packages/sdk/client/src/client.ts:HarnessClient+0` | packages/sdk/client/src/client.ts | 193–665 | 连接管理、方法代理、通知订阅、附件上传 |
| 26 | `packages/sdk/client/src/api.ts:DeepSeekHarness+0` | packages/sdk/client/src/api.ts | 22–387 | 高层门面：`run` = prompt+订阅+wait、自动重连 |
| 27 | `packages/sdk/client/src/launch.ts:resolveDshLaunch+0` | packages/sdk/client/src/launch.ts | 128–145 | 进程拉起、stdio 管道、cwd 隔离、收尸策略 |
| 28 | `packages/acp/acp/src/index.ts:name+0` | packages/acp/acp/src/index.ts | 59–59 | 插件名 `acp` |
| 29 | `packages/acp/acp/src/index.ts:Config+0` | packages/acp/acp/src/index.ts | 85–95 | ACP 配置 schema：端口、`sessionListPageSize` 等 |
| 30 | `packages/acp/acp/src/index.ts:apply+0` | packages/acp/acp/src/index.ts | 96–120 | 插件体：捕获注入服务、建 AcpSession 表、启动 stdio bridge |
| 31 | `packages/acp/acp/src/index.ts:initialize+0` | packages/acp/acp/src/index.ts | 179–198 | 握手：探测图片能力、`sessionCapabilities`、**不挂载插件** |
| 32 | `packages/acp/acp/src/index.ts:newSession+0` | packages/acp/acp/src/index.ts | 199–240 | 建会话、挂载、返回 ACP `session` |
| 33 | `packages/acp/acp/src/index.ts:resumeSession+0` | packages/acp/acp/src/index.ts | 241–292 | 恢复会话、cwd 校验、断连收尸 |
| 34 | `packages/acp/acp/src/index.ts:listSessions+0` | packages/acp/acp/src/index.ts | 293–332 | 列会话、过滤、分页 |
| 35 | `packages/acp/acp/src/index.ts:setSessionConfigOption+0` | packages/acp/acp/src/index.ts | 333–346 | 改会话配置项 |
| 36 | `packages/acp/acp/src/index.ts:closeSession+0` | packages/acp/acp/src/index.ts | 347–360 | 关闭会话 |
| 37 | `packages/acp/acp/src/index.ts:prompt+0` | packages/acp/acp/src/index.ts | 361–379 | 委托 `AcpSession.prompt`、ACP `message` 返回 |
| 38 | `packages/acp/acp/src/index.ts:authenticate+0` | packages/acp/acp/src/index.ts | 380–400 | 认证方法路由 |
| 39 | `packages/acp/acp/src/session.ts:AcpSession+0` | packages/acp/acp/src/session.ts | 93–529 | ACP 会话主类：prompt、事件投影、模型控制 |
| 40 | `packages/acp/acp/src/session.ts:AcpSession.create+0` | packages/acp/acp/src/session.ts | 119–130 | 建会话工厂 |
| 41 | `packages/acp/acp/src/session.ts:AcpSession.resume+0` | packages/acp/acp/src/session.ts | 141–155 | 静态恢复：`agents.resume`、表登记 |
| 42 | `packages/acp/acp/src/session.ts:AcpSession.prompt+0` | packages/acp/acp/src/session.ts | 223–312 | 投递 prompt、注册取消钩子 |
| 43 | `packages/acp/acp/src/session.ts:AcpSession.cancel+0` | packages/acp/acp/src/session.ts | 313–323 | 取消 in-flight prompt |
| 44 | `packages/acp/acp/src/session.ts:SubagentLifecycle+0` | packages/acp/acp/src/session.ts | 25–33 | 子代理解耦接口：`drainDescendants`/`waitForTreeWork` |
## 4. SDK 与 ACP 的差异对照

| 维度 | SDK（stdio JSON-RPC） | ACP（Agent Client Protocol） |
|---|---|---|
| 消费者 | 嵌入方、测试、编排脚本 | Zed 等 ACP 兼容编辑器/编排器 |
| 协议 | 自定义 JSON-RPC 逐行 | ACP 标准（HTTP+JSON 或 stdio） |
| 方法集 | 11 个（create/prompt/wait/query/resume/attachments/approval/question/auth） | 7 个（create/prompt/resume/cancel/approval/question/auth） |
| 通知 | `session.event`/`session.status`/`session.closed` | `session/update`/`agent/created`/`agent/ended`/`session/ended` |
| 会话存储 | 服务端持久化（`session/export`/`session/delete`/`session/list`/`session/get`） | 编辑器侧自带存储，ACP 不提供 |
| 子代理 | `session/wait` 两层同步、`session.status` 仅根 | `SubagentLifecycle` 解耦接口、ACP `agent/created`/`agent/ended` |
| 授权/提问 | 反向请求 `agent/approval` `agent/question` | 同 SDK、反向请求 `client.request` |
| 插件挂载 | `session/create` 即挂载 | `initialize` **不挂载**，`session/create` 挂载 |
| 图片能力 | `SdkServerCapabilities.supportsImages`（运行时查） | `initialize` 探测 `supportsImages` |
| 断开收尸 | `performShutdown` + client 同步收尸 | `AggregateError('ACP agent teardown failed for N session(s)')` |

---

## 5. 关键流程：prompt → 进度 → 终局 → wait

### 5.1 SDK

```mermaid
sequenceDiagram
  participant C as Client
  participant S as HarnessSdkJsonRpcServer
  participant K as Kernel (agents/session)
  C->>S: session/prompt {sessionId, message}
  S->>K: session.followup(message)
  S-->>C: {messageId}
  Note over S,K: 进度由 session.event/session.status 通知
  C->>S: session/wait {sessionId, messageId}
  S->>K: agent.whenIdle()
  S->>K: 比对 session.seq
  S-->>C: {status, events[], lastEventSeq}
```

### 5.2 ACP

```mermaid
sequenceDiagram
  participant E as Editor
  participant A as AcpServer
  participant K as Kernel
  E->>A: session/prompt {sessionId, message}
  A->>K: session.followup(message)
  A-->>E: {message: ACP Message}
  Note over A,K: 进度由 session.update 通知（内核 event 映射）
  E->>A: 无显式 wait（ACP 无 wait 方法，靠通知轮询或自行实现）
```

---

## 6. 常见错误与排查表

| 现象 | SDK 错误/行为 | ACP 错误/行为 |
|---|---|---|
| 同一会话并发 prompt | `'session is already active: X'` / `'a prompt is already in flight for this session'` | 同 SDK（复用 `HarnessSdkJsonRpcServer`） |
| resume 子代理会话 | `subagent session "X" cannot be resumed directly; resume its root session instead` | `'session is not resumable'` |
| cwd 不符 | 无此校验（server 单 cwd） | `session cwd does not match: X`（resume 前查 persisted、后查 record） |
| Agent 被桥外拆掉 | `assertLiveAgent` 在投递前后各拦一次 | prompt 准入前后各查 `ctx.agents.get`；`prompt was not queued: the agent was disposed outside the bridge` |
| 子进程崩溃 | `RequestTimeoutError`/失败带 exit code+stderr 尾 | 连接 `closed` → warn + quiesce |
| 提问回答缺 id | `BAD_ANSWER`（覆盖性校验） | — |
| 授权回答非法 | `TypeError('approval/request response requires an allowed-once, rejected, or cancelled outcome')` | outcome 只映射三值 |
| 图片非法 | 附件准入错误 | `image mimeType must be image/png, image/jpeg, image/webp, or image/gif` / `image data must be canonical base64` / `model "X" does not declare image input` |
| 拆桥失败 | `AggregateError(…,'SDK server teardown failed')`（单失败原样抛） | `AggregateError('ACP agent teardown failed for N session(s): <errorChain…>')` |
| 模型路由不存在 | `no adapter registered for provider "X"`（deepseek-official 会现场补挂） | ACP initialize 只探测图片能力；会话创建失败经 create 路径抛 |

---

## 7. 与其他专题的关系

- **会话事件从哪来、通知转的是什么**：`session.event` 里的每一条是内核 committed 事件——见 [`数据平面专题`](./数据平面专题.md)。
- **`subagent.started/finished` 与 `drainDescendants/waitForTreeWork` 的原主**：见 [`子代理与协作专题`](./子代理与协作专题.md)；ACP 桥用结构接口 `SubagentLifecycle` 解耦（不 import subagent 包）。
- **`session/query` 的四条原生命令**（/compact /permission /plan /goal）本体：分别见 [`会话检索与压缩专题`](./会话检索与压缩专题.md)、[`设置凭证与交互专题`](./设置凭证与交互专题.md)、[`计划目标与交付物专题`](./计划目标与交付物专题.md)。
- **MCP 挂载语义**（stdio/http、failOnStartupError）：见 [`MCP与连接器专题`](./MCP与连接器专题.md)。
- **profile 与插件加载**（`--profile sdk`、`--patch`）：见 [`插件管理专题`](./插件管理专题.md) 与 `docs/sourceReader/05`。