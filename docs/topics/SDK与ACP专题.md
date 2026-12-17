# SDK 与 ACP 专题 · 两条对外自动化协议面（stdio JSON-RPC SDK 运行时 与 ACP 编辑器桥）

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）
> 范围：讲透把同一套 harness 暴露给外部程序的**两条协议面**——**SDK 三包**（`packages/sdk/protocol`：方法/通知词汇表与逐行 JSON-RPC 传输；`packages/sdk/server`：把 harness 装成 stdio JSON-RPC 运行时的 cordis 插件；`packages/sdk/client`：进程客户端、进程拉起/收尸、高层门面）与 **ACP 桥**（`packages/acp/acp`：automation-only Agent Client Protocol server，给 Zed 一类编辑器/编排器接入）。**明确不覆盖**：会话事件与持久化本身（见 [`数据平面专题`](./数据平面专题.md)）、子代理生命周期（见 [`子代理与协作专题`](./子代理与协作专题.md)）、MCP 客户端实现（见 [`MCP与连接器专题`](./MCP与连接器专题.md)）、提问/授权业务本身（见 `docs/sourceReader/04`）。
> 读完能回答：`dsh --profile sdk` 起的是什么进程、谁会连它？SDK 和 ACP 都是「把 harness 装成 JSON-RPC 服务」，为什么要两套、各给谁用？`session/prompt` 返回 `messageId` 时模型开始跑了吗？`session/wait` 为什么在 `agent.whenIdle()` 之后还要再查一遍子代理树、还要比对 `session.seq`？同一个会话并发两个 prompt，SDK 和 ACP 各是什么行为？resume 一个子代理会话为什么被拒？ACP 的 `cancelled` 与 `end_turn` 怎么分——hook 中止为什么算 `end_turn`？授权（approval）和用户提问（user question）为什么要走「反向请求」、而且授权永不持久？

---

## 0. 结论速览（30 秒版）

- **两套协议面，服务两类消费者。** SDK（`packages/sdk`）是「自家自动化协议」：一个 harness 进程挂在 stdin/stdout 上，客户端程序（`HarnessClient` 或高层 `DeepSeekHarness`）远程驱动会话——典型消费者是嵌入方、测试、编排脚本。ACP（`packages/acp`）是「行业协议适配」：按 Agent Client Protocol 对外，让已经会说 ACP 的编辑器/agent 编排器（Zed 等）把 DSH 当作一个可选后端 agent。两边共用同一套内核服务（agents/session/llm/attachments），差异全在协议外壳。
- **SDK 服务端是一个 cordis 插件，不是独立服务。** `packages/sdk/server/src/index.ts:apply+0`（插件名 `sdk-jsonrpc-server`）把 `process.stdin/stdout` 接到传输层；客户端默认用 `--profile sdk` 拉起整个 `dsh` 运行时（`packages/sdk/client/src/launch.ts:resolveDshLaunch+0`：profile 默认 `'sdk'`）。
- **prompt 是「投递」不是「完成」。** `HarnessSdkJsonRpcServer.prompt` 只把用户消息 `followup` 进会话并返回 `messageId`；进度与终局靠通知（`session.event`/`session.status`）和显式 `session/wait` 拿。想「一问一答」用客户端门面 `DeepSeekHarness.run`（自动 prompt+订阅+等 idle）。
- **斜杠命令走原生路径，不走 prompt。** `query` 先识别命令（`/compact` `/permission` `/plan` `/goal`），命中就交给命令服务执行、失败**绝不回退**成 prompt；命令的完成以 `session.query.completed` 通知收尾（观察者 `QueryActivity`）。
- **wait 是「根静止 + 整棵子代理树静止 + 期间没有新事件」三重判据。** 单看 `agent.whenIdle()` 会被「根 idle 但孩子还在跑」骗过；不比对 `session.seq` 会被「检查间隙里又进了一条消息」骗过；两者都过还要检查记录里有没有 live failure（有失败但没有后继持久终局时 wait 要替它抛）。
- **ACP 会话同时只允许一个 prompt。** `AcpSession.prompt` 遇到已有 in-flight 直接 `invalidParams('a prompt is already in flight for this session')`；SDK 侧则允许排队投递（`followup` 入 inbox），两边语义不同。
- **ACP 的停止原因是精心映射的。** `packages/acp/acp/src/codec.ts:turnEndToStopReason+0`：`completed→end_turn`、`max-tokens→max_tokens`、`interrupted→cancelled`，而 `aborted/blocked/error→end_turn`——`cancelled` 只留给客户端显式 `session/cancel` 与拆桥，hook 中止算「普通静止」。
- **两条「服务端反过来问客户端」的通道都刻意保守。** 用户提问（`user-question/ask`）要客户端在 `initialize` 声明能力才启用；授权（`approval/request`）只给一次性选项（allow-once/reject-once），**永不**从客户端回答推导持久授权。
- **shutdown 是有序的一锤子买卖。** `performShutdown`：先断生命周期（`lifetime.abort`、提问桥关闭），等住进行中的会话创建与命令任务，再逐个拆 Agent、排空子代理树、最后拆 LLM 路由（路由先于其依赖的鉴权服务）；任何失败聚合进 `AggregateError('SDK server teardown failed')`，绝不静默。

---

## 1. 生产视角：两条协议面各自怎么被用起来

### 1.1 参与者、真实入口与前置条件

| 参与者 | 真实入口 | 前置条件 | 产出 |
|---|---|---|---|
| 嵌入方程序 | `new HarnessClient()`（自动 spawn `dsh --profile sdk`）或 `DeepSeekHarness` 门面 | 已 `pnpm install`  workspace；能解析到 `dsh` 可执行或完整源码启动三件套 | 子进程 + 一条 stdio JSON-RPC 通道 |
| 嵌入方程序 | `harness.run('任务文本')` | 同上；门面会自动 initialize | `RunResult`（含 finalResponse/finishReason） |
| 手工调试 | `dsh --profile sdk`，stdin/stdout 直连 JSON-RPC | profile 里挂了 `sdk-jsonrpc-server` 插件 | 服务端运行时 |
| 编辑器/编排器 | ACP 客户端 spawn `dsh --profile <含 acp 插件的 profile>` | profile 挂 `acp` 插件；ACP `initialize` 握手 | ACP 会话 + `session/update` 流 |
| 子代理（进程外） | `subagent-acp` 后端连 ACP 桥 | 见 `子代理与协作专题` | 外部 harness 实例当子代理 |
| 会话被驱动方 | `session/prompt` → `session/event`/`session.status` 通知 → `session/wait` | 会话属主是本 server（`ownsAgent`） | 消息投递 + 事件流 + 静止确认 |
| 命令用户 | `session/query('/compact …')` | 命令服务已加载 | `CommandExecution` + 稍后 `session.query.completed` |
| 宿主（回答提问/授权） | 反向请求 `user-question/ask`、`approval/request` 的响应方 | initialize 声明 `capabilities.userQuestions` / `approvalRequests` | 结构化回答 / 一次性授权决定 |

两个容易忽略的前置条件：

1. **SDK 服务端的 provider 路由可能是「现场补挂」的。** `initialize` 发现 profile 里没有该 provider 的适配器时，若 provider 是 `deepseek-official`，server 会现场 `ctx.plugin(DeepSeekAuth)` + `ctx.plugin(LlmDeepSeek)` 补出这条路由（挂失败会回滚鉴权服务）；换一个别的 provider 则直接报 `no adapter registered for provider "X"`（`packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.initialize+0`）。
2. **ACP 桥不做 preset 组装。** `newSession` 的注释写得很硬：模型侧配置留在宿主平面，agent 从全局层读它们；部署若配了 roster，需要自己先 join（见 agent-preset-registry README「Composing a child agent」）。

### 1.2 SDK 主流程

```mermaid
sequenceDiagram
  participant C as HarnessClient（父进程）
  participant P as dsh --profile sdk（子进程）
  participant S as HarnessSdkJsonRpcServer
  participant A as Agent/Session 内核
  C->>P: spawn（resolveDshLaunch：argv --profile sdk --patch …）
  C->>S: initialize{cwd,provider,model,…}
  S->>S: 缺路由→现场挂 DeepSeekAuth+LlmDeepSeek；resolveCallConfig 预检
  S->>S: awaitStartup（startupWaitMs 预算：等 MCP 首连等 loader 后完成的工作）
  S-->>C: serverInfo
  C->>S: session/prompt{sessionId,contentBlocks}
  S->>A: getOrCreateSession→assertLiveAgent→durablePromptContent→followup
  S-->>C: {messageId}（投递回执，不是结果）
  A-->>S: session.event / session.status（持续）
  S-->>C: 通知转发（session.event/session.status/subagent.*）
  C->>S: session/wait{sessionId}
  S->>A: whenIdle→waitForTreeWork→复查 idle+seq+failure
  S-->>C: {}（静止确认；有 live failure 则抛）
  C->>S: shutdown
  S->>S: performShutdown（有序拆桥）
  S-->>C: {} → 进程 exit 0
```

环节小结：`prompt` 快（两次活体校验 + 附件准入后投递即返回）；「结果」由事件流与 `wait` 构成；`run` 门面把这三步包成一个 Promise。

### 1.3 ACP 主流程

```mermaid
sequenceDiagram
  participant E as ACP 客户端（编辑器/编排器）
  participant B as acp 插件（stdio 上的 ACP server）
  participant S as AcpSession
  participant A as Agent/Session 内核
  E->>B: initialize → capabilities（prompt.image 取决于模型声明）
  E->>B: session/new{cwd,mcpServers}
  B->>S: AcpSession.create（挂 MCP、建 Agent）
  B-->>E: {configOptions: model / reasoning_effort}
  E->>B: session/prompt{sessionId,promptBlocks}
  B->>S: prompt（in-flight 互斥；准入前后双重活体校验）
  S->>A: admitAcpPrompt→createUserMessage→followup
  A-->>S: assistant/message / tool/call / tool/result（committed）
  S-->>E: session/update（经 outputTail 串行，agent_message_chunk/agent_thought_chunk/tool_call…）
  A-->>S: turn/end + status idle
  S-->>E: prompt 响应{stopReason}（结算：等准入完成+静止+输出排空）
  E->>B: session/cancel（可选）→ 结算为 cancelled
  E->>B: 连接关闭 → quiesce()（逐会话拆、失败聚 AggregateError）
```

审批插曲：内核发出 `approval/request` 时，桥把它译成 ACP 的 `session/requestPermission`（只有 allow-once / reject-once 两个选项），客户端选什么就映射成 `allowed-once`/`rejected`/`cancelled`——桥**从不**把一次回答变成持久放行。

---

## 2. 结构视角：三包一插件

| 文件 | 行数 | 职责 |
|---|---|---|
| `packages/sdk/protocol/src/types.ts` | 248 | 全部 wire 类型：请求/通知/反向请求的合并注册表（`HarnessSdkRequestMap`/`HarnessSdkNotificationMap`）、`CommandExecution`、提问载荷、`JsonRpcRequest`/`JsonRpcNotification` 帧型 |
| `packages/sdk/protocol/src/transport.ts` | 286 | `JsonRpcLineTransport`：逐行 JSON-RPC over 字节流；`JsonRpcTransportPeer` 接口；`JsonRpcResponseError` |
| `packages/sdk/server/src/index.ts` | 115 | cordis 插件 `sdk-jsonrpc-server`：`JsonRpcConfig`（`maxTokensAsSuccess`、`startupWaitMs`+测试钩子 input/output/exit/processEvents）；stdio 接线 |
| `packages/sdk/server/src/server.ts` | 782 | `HarnessSdkJsonRpcServer`：initialize/prompt/query/resume/wait/shutdown/工作目录、会话登记、授权桥接 |
| `packages/sdk/server/src/query-activity.ts` | 162 | `QueryActivity`：命令落地后的静止观察者，负责 `session.query.completed` |
| `packages/sdk/server/src/query-input.ts` | 27 | `queryCommand`：按命令服务的 descriptor 识别斜杠命令 |
| `packages/sdk/server/src/query-content.ts` | 74 | `queryContent`/`queryCommandImages`：query 载荷校验与命令附带图片 |
| `packages/sdk/server/src/user-questions.ts` | 78 | `SdkUserQuestionBridge`：提问业务事件 ↔ 反向请求 |
| `packages/sdk/server/src/process-events.ts` | 82 | `RuntimeProcessEvents`/`observeRuntime`：SIGINT 等进程事件→unloading 观察 |
| `packages/sdk/client/src/client.ts` | 665 | `HarnessClient`：传输接线、请求超时、通知订阅、提问应答、进程失败上下文 |
| `packages/sdk/client/src/api.ts` | 387 | `DeepSeekHarness`/`HarnessSession` 门面、`RunOptions`、`validatedSessionEvent`、`finalResponse` |
| `packages/sdk/client/src/launch.ts` | 157 | 解析 `dsh` 可执行或源码启动（tsx + `sdk-source.cordis.patch.yml`），构造 argv/env |
| `packages/sdk/client/src/dispose.ts` | 99 | `disposeRuntimeProcess`：EOF 宽限、强杀、stderr 尾部回收 |
| `packages/acp/acp/src/index.ts` | 529 | cordis 插件 `acp`：ACP 连接装配、agent 方法实现、事件桥、审批桥、quiesce |
| `packages/acp/acp/src/session.ts` | 536 | `AcpSession`：单会话生命周期、prompt 准入/结算、事件→更新串行 |
| `packages/acp/acp/src/content.ts` | 237 | ACP 内容准入：图片解码/校验、模型图片能力探测、块→持久附件 |
| `packages/acp/acp/src/updates.ts` | 111 | committed 事件 → ACP `session/update` 投影 |
| `packages/acp/acp/src/model-control.ts` | 195 | `AcpModelControl`：`model`/`reasoning_effort` 两个 configOption |
| `packages/acp/acp/src/mcp.ts` | 143 | `mountAcpMcpServers`：ACP 客户端给的 MCP server 配置逐个挂进会话 |
| `packages/acp/acp/src/codec.ts` | 35 | `turnEndToStopReason`：内核终局 → ACP 停止原因 |

---

## 3. 线上协议与传输（sdk/protocol）

### 3.1 词汇表：7 个请求、6 种通知、2 条反向请求

`HarnessSdkRequestMap`（方法词汇表的权威清单见 `packages/sdk/protocol/src/types.ts:HarnessSdkRequestMap+0`，接线由 `packages/sdk/protocol/src/transport.ts:JsonRpcTransportPeer+0` 消费）：

| 方法 | 参数要点 | 返回 |
|---|---|---|
| `initialize` | `cwd,provider,model`；可选 `reasoningEffort,maxTokens,approvalRequests,capabilities.userQuestions` | `{serverInfo}` |
| `session/prompt` | `sessionId,contentBlocks`；可选 `timeZone`（必须 UTC 或 IANA Area/Location） | `{messageId}` |
| `session/query` | 同上 + 文本可为斜杠命令 | prompt 回执或 `{kind:'command',execution}` |
| `session/resume` | `sessionId`；可选 `permissionMode` | `{}` |
| `session/wait` | `sessionId` | `{}` |
| `session/working-directory/get` / `set` | `sessionId`（set 带 `path`） | 目录字符串 |
| `shutdown` | — | `{}`（flush 后进程 exit 0） |

`HarnessSdkNotificationMap`（服务端→客户端）：

| 通知 | 载荷要点 |
|---|---|
| `session.event` | 一条 committed 会话事件（`validatedSessionEvent` 在客户端侧把关） |
| `session.status` | Agent 状态变化 |
| `session.query.completed` | `{sessionId,commandId,finishReason,finalResponse}`（命令静止后唯一收尾） |
| `subagent.started` / `subagent.finished` | 树内子代理起止（finished 带 `provider,agentId,parentSessionId,childSessionId,status,stopReason,lastAssistantMessage`） |
| `user-question.cancelled` | `{requestId}`：提问被 abort 的旁告 |

反向请求（服务端→客户端，客户端要挂 handler）：`user-question/ask`（带 `questions[]`），`approval/request`（带工具调用上下文；回答 outcome 只许 `'allowed-once'|'rejected'|'cancelled'`）。

### 3.2 JsonRpcLineTransport 的四条硬规则

`JsonRpcLineTransport`（`packages/sdk/protocol/src/transport.ts:JsonRpcLineTransport+0`）：

1. **帧按字段判定**：`id+method`=请求；`id` only=响应；`method` only=通知。坏行**直接忽略**（不报错、不断线）。跨块 UTF-8 用 `StringDecoder` 拼。
2. **出站 id 是 `req_<uuid去横杠>`**，pending 表按 id 匹配响应。
3. **AbortSignal 的语义是「放弃」不是「取消」**：信号 abort 时把该请求摘出 pending，迟到的响应到达时被忽略；对端如果回 `-32700`（它自己也放弃了）则静默。
4. **失败一次性落定**：第一个传输/协议失败经 `failPending` 记录后，后续所有出站请求直接拒绝。错误响应转成 `JsonRpcResponseError`；未知方法 `-32601`，handler 异常 `-32603`（message 原样带出）。`objectParams` 把数组/标量 params 归一成 `{}`。

---

## 4. SDK 服务端（sdk/server）

### 4.1 插件装配：服务端寄生在 dsh 运行时里

`packages/sdk/server/src/index.ts:apply+0`：插件名 `sdk-jsonrpc-server`，`inject ['agents']`。生产接线用 `process.stdin/stdout/process.exit`（测试用 config 钩子替换）。JSDoc 契约：effect 拆dispose 时关停 SDK 创建的 agent 并关闭传输；`shutdown` 的响应**先 flush**，再 dispose 根运行时，进程 exit 0；EOF 和信号导致的根拆dispose 归 app bin 管，不归插件。

### 4.2 initialize：校验→补路由→预检→等启动

`HarnessSdkJsonRpcServer.initialize`（`packages/sdk/server/src/server.ts:HarnessSdkJsonRpcServer.initialize+0`）：

- 参数硬校验：`approvalRequests` 必须布尔；`reasoningEffort` 非空串；`maxTokens` 正安全整数——违规 `TypeError`。
- **缺路由现场补**：`hasAdapterFor(provider)` 为假且 provider 是 `deepseek-official` 时，`ctx.plugin(DeepSeekAuth)`（若 profile 没有）+ `ctx.plugin(LlmDeepSeek)`；LLM 挂载失败时把刚挂的 auth 回滚掉再抛。别的 provider 直接 `no adapter registered for provider "X"`。
- `llm.resolveCallConfig({provider,model,reasoningEffort?,maxTokens?})` 预检这条路由真的可用（失败即 initialize 失败）。
- `awaitStartup()`：对「loader 结算后才完成的启动工作」（典型：MCP manager 各 server 的第一次连接）最多等 `startupWaitMs`；预算耗尽就把还在进行的工作记日志放行，其结果后续接入。
- 最后落字段：`cwd=resolve(params.cwd)`、provider/model/reasoningEffort/maxTokens、`approvalRequests` 开关、`userQuestions.enabled = capabilities.userQuestions === true`、`initialized=true` 并 resolve `initialization`。返回 `serverInfo{name:'deepseek-harness-sdk-runtime',version:'0.0.1'}`。

### 4.3 prompt：投递语义与两次活体校验

`HarnessSdkJsonRpcServer.prompt`（…`:HarnessSdkJsonRpcServer.prompt+0`）：

1. `initialized` 与 `lifetime.signal.throwIfAborted()` 把关。
2. `promptTimeZone(params.timeZone)`：显式时区必须 UTC 或 IANA Area/Location，否则 `TypeError`；它进 `createUserMessage` 的 `source:{kind:'user',clientTimeZone}`，用于后续上下文时间口径。
3. `getOrCreateSession` → `assertLiveAgent`。注释点明了为什么要有活体校验：**agent-loop-only 的 reload 会拆掉 loop 的 agents 而 SessionRecord 还留着**，被留存的 handle 对 `followup` 会**静默吞**——所以投递前必须对照活注册表。
4. `durablePromptContent`（`packages/sdk/server/src/query-content.ts` 同源逻辑）：文本直传；图片走附件准入，跨异步边界后再做一次 `assertLiveAgent`（拆桥可能发生在准入期间）。
5. `rec.handle.agent.followup(message)`，返回 `{messageId}`。**没有「忙则拒绝」**——会话忙时消息进 inbox 排队，这正是与 ACP 单 in-flight 的对照点。

### 4.4 query：斜杠命令的原生化与 QueryActivity

`HarnessSdkJsonRpcServer.query`（…`:HarnessSdkJsonRpcServer.query+0`）：先 `initialized`+`shuttingDown` 把关；`queryCommand(text, commands)`（`packages/sdk/server/src/query-input.ts:queryCommand+0`）按命令服务的 descriptor 识别；命中则走命令路径——构造 `QueryActivity` 订阅**先于**命令启动（防快输入/快完成漏采），`commands.execute` 执行，`accept(execution)` 记录 `commandId+result`，返回 `{kind:'command',execution:{commandId,result}}`；**识别成功的命令失败绝不回退成 prompt**。未命中 → 落回 `prompt`。

`QueryActivity`（`packages/sdk/server/src/query-activity.ts:QueryActivity+0`）是命令的「静止+终局」观察者：

- 只观察自己会话（`session !== agent.session` 直接返回）且受 `ownsInvocation` 门控。
- `input` 标志：命令带入了后续输入时，须等 `agent.whenIdle()` 落定 `inputIdle`（被取消的驱动可能先 publish idle 再启动排队输入——注释写明）。
- goal 命令额外盯 `goal/updated`：保留 goal 的**首个**终局（`goalOutcome` 不被后来者覆盖），goal 服务中途被卸时 `finish('error','The goal service was unloaded before the goal finished.')`。
- `check()` 判定次序：`result.kind==='error'` → `finish('error', text)`；goal 路径要 outcome+idle 齐了才 finish；纯 input 路径用 `turnReason`；否则 `finish('completed', result.text ?? '')`。
- `finish` 发 `session.query.completed{sessionId,commandId,finishReason,finalResponse}` 然后 `close()` 释放全部监听。

### 4.5 resume：提醒恢复的例外

`HarnessSdkJsonRpcServer.resume`（…`:HarnessSdkJsonRpcServer.resume+0`）：

- 会话已被 **reminder 排定恢复**（`scheduledSessions`）时：带 `permissionMode` 直接报 `cannot override permissions of a session already restored by a reminder; use /permission`；否则接管那条恢复 promise。
- 已打开/正在打开 → `SDK session is already open or opening: <id>`。
- 其余走 `openSession(sessionId, true, permissionMode)`。

### 4.6 wait：三重静止判据 + live failure 代言

`HarnessSdkJsonRpcServer.wait`（…`:HarnessSdkJsonRpcServer.wait+0`）循环体：

```ts
this.assertLiveAgent(rec, params.sessionId)
await agent.whenIdle()
const idleSeq = agent.session.seq
const children = await subagents?.waitForTreeWork(agent)
this.assertLiveAgent(rec, params.sessionId)
if (!children && agent.status === 'idle' && agent.session.seq === idleSeq) {
  if (rec.failure !== undefined) throw rec.failure.error
  return {}
}
```

三个判据各堵一个洞：`whenIdle` 管根；`waitForTreeWork` 管「根 idle 但子代理树还在推进」；`session.seq` 不变管「检查间隙又进消息」。`rec.failure` 是桥在 `agent/error` 上记下的 live failure——**Agent 活着失败、又没有后继持久终局事件时，wait 负责替它抛**，否则调用方会拿到「成功静止」。

### 4.7 会话创建：去重、子代理拒入、恢复时保留推理档

`getOrCreateSession`（…`:HarnessSdkJsonRpcServer.getOrCreateSession+0`）先摘 `scheduledSessions`、再按 `sessionCreations`（sessionId→Promise）去重并发创建。`createSession`（…`:HarnessSdkJsonRpcServer.createSession+0`）关键行为：

- `permissionMode` 存在但 profile 没有 permission-presets 服务 → 直接错。
- **resume 前先 `stat` 持久 header**：`header.origin === 'subagent'` → `subagent session "X" cannot be resumed directly; resume its root session instead`——子代理会话只能随根恢复。
- `agentOptions` 从 initialize 的 provider/model/reasoningEffort/maxTokens 组装（absent 字段不写 key）。
- cwd 经 `fs.processPath(await fs.resolve(cwd))` 规范化后写进 header `meta.cwd`（SessionHeader.cwd 记录「规范拼写」）；有 preset 时另存 `agentPreset: createdPreset`。
- **resume 的 setup**：preset 按 `presets.presetForSession(agent.session)` 回挂；`permissionMode` 有则 `permissions.set`；模型选择用 initialize 的路由**替换**恢复会话的原选择——但当 provider+model 相同且原 `reasoningEffort` 存在时，**保留原推理档**（用户换个 effort 再 resume 不会被 initialize 的默认值吃掉）。
- create 的 setup 挂 `createdPreset`。

### 4.8 shutdown：固定顺序与失败聚合

`shutdown` 经 `shutdownTask ??=` 幂等；`performShutdown`（…`:HarnessSdkJsonRpcServer.performShutdown+0`）顺序：

1. `shuttingDown=true`；`lifetime.abort('SDK server is shutting down')`；`userQuestions.close()`；`initialization.resolve()`（别让还没 initialize 完的人挂死）。
2. `allSettled` 进行中的 `sessionCreations` 与 `commandTasks`；`queryInvocation.disable()`；清 `sessionCreations/scheduledSessions`。
3. 快照 `sessions` 并清空；逐个调用登记的 disposers（失败收集不中断）。
4. `subagents.drainDescendants(所有 record 的 agent)`——子代理先于父拆。
5. `allSettled`：`goalLifetime.dispose`、每个 `rec.handle.dispose`、LLM 路由（路由先拆，其依赖的 authFiber 在 `finally` 里拆；路由失败不留下孤悬鉴权服务）。
6. 失败恰好 1 个→原样抛；多个→`AggregateError(failures,'SDK server teardown failed')`。

### 4.9 两条反向通道：提问桥与授权瀑布

**提问**（`packages/sdk/server/src/user-questions.ts:SdkUserQuestionBridge+0`）：瀑布监听 `user-questions/request`；`enabled && ownsAgent(agent)` 才接管，否则 `next()` 交还默认策略。`ask` 用 `AbortSignal.any([request.signal, 桥自身 shutdown])`：abort → 通知 `user-question.cancelled{requestId}` + `ASK_ABORTED`；正常路径 `transport.request('user-question/ask',{requestId,sessionId,questions})`。`parseHostAnswer` 严到「问题 id 必须完整覆盖、不重不漏」：cancelled 只许单 key；answers 每项 `{id,selected,custom?}`；id 集合与 questions 不等 → `BAD_ANSWER`。错误码四个：`ASK_ABORTED/ASK_CANCELLED/PROVIDER_ERROR/BAD_ANSWER`。

**授权**（server.ts 内 `ctx.on('approval/request', …)`）：未开 `approvalRequests` 或 agent 不属本 server → `next()`；否则 `transport.request('approval/request', params, signal)`，客户端回的 outcome 不是三值之一就 `TypeError('approval/request response requires an allowed-once, rejected, or cancelled outcome')`。**没有任何路径**把一次 allow 变成持久 grant。

---

## 5. SDK 客户端（sdk/client）

### 5.1 HarnessClient：请求、订阅、提问应答

`packages/sdk/client/src/client.ts:HarnessClient+0`：

- 两个构造重载：`options` 注入已建好的 transport（测试/进程内）；`(options, runtime)` 走 `resolveDshLaunch` 生成 spawn 规格。`start()` 接线 transport：入站通知扇出到订阅、`user-question/ask` 反向请求按 `onUserQuestion` 回调应答（`userQuestions` Map 持 `requestId→AbortController`，重复 requestId → `SdkProtocolError('duplicate user-question requestId')`）、`user-question.cancelled` 通知 abort 对应 controller。
- `initialize`：有 `onUserQuestion` 时自动在 params 里点亮 `capabilities.userQuestions`；超时用 `initializeTimeoutMs`。
- `prompt`→`{messageId}`；`resumeSession`/`getWorkingDirectory`/`setWorkingDirectory` 薄封装。
- `request(method,params,timeoutMs)`：超时 `RequestTimeoutError`；传输失败会**加进程上下文**——exit code + stderr 尾部（子进程崩了，报错里能看到它崩前说了什么）。
- `subscribe(filter)` → `NotificationSubscription`（`AsyncIterable`，`next/tryNext/close`）；`subscribeSessionTree(sessionId)` 把 `session.event/session.status` 加 `subagent.started/finished`（按 `parentSessionId` 匹配）收进一条流——看「整棵树」用这个。
- `close()`：abort 全部在飞提问、拆 runtime。
- 错误类：`TransportClosedError`（流断）、`RequestTimeoutError`、`SdkProtocolError`（协议违例）。
- 辅助导出：`normalizeInput`（string→text block）、`queryInput`（客户端侧命令识别，与服务端 `queryCommand` 对称）、`createProcessHarnessClient`。

### 5.2 进程拉起与收尸

`packages/sdk/client/src/launch.ts:resolveDshLaunch+0`：

- profile 默认 `'sdk'`；argv = `[node, ...nodeArgs, '--profile', profile, '--patch', <patches…>]`；`DSH_HOME` 可选注入；`processCwd` 与调用者 cwd 词法解析分离。
- `resolveDshNodeLaunchFromManifests`：优先已构建 bin（`resolveDshBinFromManifests`/`installedDshBin` 解析）；没有 bin 的源码 checkout 走 `['--import','tsx/esm', src/bin.ts]` + `src/sdk-source.cordis.patch.yml`（profile 的源码补丁）+ `TSX_TSCONFIG_PATH`——三样缺任一报「缺 built executable 且源码启动文件不全」。
- 超时族：`initializeTimeoutMs`（默认 `DEFAULT_INITIALIZE_TIMEOUT_MS=10_000`）、`requestTimeoutMs`、`shutdownTimeoutMs`、`disposeEofGraceMs`、`disposeGraceMs`。

`packages/sdk/client/src/dispose.ts:disposeRuntimeProcess+0`：先 EOF 宽限（让 server 自己 flush shutdown 响应），到期强杀；回收 stderr 尾部供失败上下文。

### 5.3 高层门面：DeepSeekHarness 与 HarnessSession

`packages/sdk/client/src/api.ts:DeepSeekHarness+0`：

- `start()`：建 client + initialize；`session(sessionId?)` 取/建 `HarnessSession`；`resumeSession`；`close()`。
- `run(input, options)` 一次一问：内部 `prompt` + 订阅该会话 + 等 `session.query.completed`/idle → `RunResult`。回执由 record 类（`packages/sdk/client/src/api.ts:RunActivity+0`）按 `messageId` 或 `commandId` 归集事件；`finalResponse(events)`（`packages/sdk/client/src/api.ts:finalResponse+0`）从事件流提取最终 assistant 文本；`validatedSessionEvent` 把关 wire 事件形状。
- `HarnessSession`（`packages/sdk/client/src/api.ts:HarnessSession+0`）：`run` 带 `onNotification` 回调；`get/setWorkingDirectory`。

---

## 6. ACP 桥（packages/acp/acp）

### 6.1 apply()：事件桥、审批桥、stdio 接线

`packages/acp/acp/src/index.ts:apply+0`（插件名 `acp`，`inject ['agents','llm','sessionPersistence','sessions']`）：

- 登记结构：`sessions Map<SessionId,AcpSession>` + `activating Set`（new/resume 并发去重）+ `closed` 标志。
- `ownedRecord(agent)`：`sessions.get(agent.session.id)` 后**还要** `record.owns(agent)`——同 id 冒名（别的 Agent 复用 id）直接拒。
- `notify`：`conn.notify(methods.client.session.update, …)`，传输层失败只 `logger.warn('acp: session/update failed')`，**不**反噬事件处理。
- 事件桥：`agent/inbox/claimed→onInboxClaimed`、`agent/error→onAgentError`、`agent/status→onAgentStatus`、`llm/adapters-updated→每个 record 的 topologyChanged`（路由表变了，configOptions 的下一次发现要重算）。
- **审批桥**：`ctx.on('approval/request')`——record 不存在或 `request.callId` 缺失 → `next()`；否则 `record.drainUpdates()`（先把在途输出排空，权限弹窗不插到流中间）再 `conn.request(requestPermission,{sessionId,toolCall:{toolCallId},options:[allow-once 'Allow once', reject-once 'Reject']})`；`cancelled→'cancelled'`，`allow-once→'allowed-once'`，其余→`'rejected'`。注释钉死：机器策略通道、一次性选项、绝不推导持久 grant。
- 传输接线：`config.stream ?? {Writable.toWeb(process.stdout), Readable.toWeb(process.stdin)}` → `createAcpAgentApp({name:'deepseek-harness-acp'})` → `.onRequest(...)` 挂 7 个方法 + `.onNotification(cancel)` → `connection = app.connect(stream)`，`conn = connection.client`。
- `quiesce()`：幂等 promise；逐 record 关闭 + 拆 owned agent（子代理先排空）；`allSettled` 后把失败用 `errorChain` 逐个展开嵌进 message，聚成 `AggregateError('ACP agent teardown failed for N session(s): …')`；`connection.closed` 的 rejection 只 warn 后同样走 quiesce；`ctx.effect(() => quiesce, 'acp.connection')` 把它接进插件拆dispose。

### 6.2 agent 方法实现

| 方法 | 位置 | 关键行为 |
|---|---|---|
| `initialize` | `packages/acp/acp/src/index.ts:implementation+0` | `imagePromptEnabled = await supportsAcpImagePrompts(ctx, config.provider, config.model)`；capabilities：`mcp.http:true`、`prompt.image:<探测值>/audio:false/embeddedContext:false`、`session.close/list/resume:{}`；`authMethods:[]`（`authenticate` 是 no-op） |
| `newSession` | `packages/acp/acp/src/index.ts:implementation+0` | `validateWorkspaceParams`；`sessionId=randomUUID`（branded）；`AcpSession.create`（`AcpMcpConfigError→invalidParams`）；连接已关的竞态 → 先 `record.close('connection closed during session/new')` 再 `internalError`；成功后 `sessions.set` + 返回 `configOptions`；**空会话也会 flush 持久化**（客户端随后能 resume 到一个真实存在的空会话） |
| `resumeSession` | `packages/acp/acp/src/index.ts:implementation+0` | 先查「已在活跃/正在激活/内核里已有」→ `invalidParams('session is already active …')`；`persistence.stat` 拿 header：不存在 → unknown session；`header.origin==='subagent'` → `'session is not resumable'`；`sameDirectory(persisted.cwd, params.cwd)` 不符 → `session cwd does not match`；resume 成功后**再验一次** record 实际 header cwd；返回 `configOptions`；`activating` 在 `finally` 释放 |
| `listSessions` | `packages/acp/acp/src/index.ts:implementation+0` | `cwd` 过滤须绝对路径；游标 `SessionListCursor{createdAt,sessionId}` 分页，页大小 `resolveSessionListPageSize`（默认 `DEFAULT_SESSION_LIST_PAGE_SIZE=100`） |
| `setSessionConfigOption` | `packages/acp/acp/src/index.ts:implementation+0` | 转给 `record.setConfig` |
| `closeSession` | `packages/acp/acp/src/index.ts:implementation+0` | `requireSession` + `record.close` |
| `prompt` | `packages/acp/acp/src/index.ts:implementation+0` | `record.prompt(params, imagePromptEnabled, requestSignal)` |
| `cancel` | `packages/acp/acp/src/index.ts:implementation+0` | `record.cancel()` |

### 6.3 AcpSession：单 in-flight 的 prompt 生命周期

`packages/acp/acp/src/session.ts:AcpSession+0`。`AcpSessionBuildOptions`（cwd/mcpServers/agentOptions/signal/notify）；`SubagentLifecycle`（`packages/acp/acp/src/session.ts:SubagentLifecycle+0`）只声明 `drainDescendants + waitForTreeWork` 两个方法、不依赖 subagent 包。

`prompt`（`packages/acp/acp/src/session.ts:AcpSession.prompt+0`）：

1. `inflight !== undefined → invalidParams('a prompt is already in flight for this session')`。
2. 造 `InflightPrompt`（`packages/acp/acp/src/session.ts:InflightPrompt+0`）：`completion`/`admission` 两个 `Promise.withResolvers`、`admissionController`、`cancellationDone`、`cancelStartedIdle`、`settlementStarted`、`outputError`、`agentError`。
3. `requestSignal` abort → `cancelPrompt('ACP prompt request cancelled')`。
4. 准入前后**各查一次** `ctx.agents.get(agent.id) === agent`，否则 `internalError('prompt was not queued: the agent was disposed outside the bridge')`——准入（图片存附件）是异步的，跨这个边界桥外拆 Agent 要能被发现。
5. `admitAcpPrompt(ctx, 当前模型选择, params.prompt, imageEnabled, admissionController.signal)` → `createUserMessage` → `agent.followup`（`followup` 抛则回滚 `messageQueued`）。
6. 失败分类：`AcpContentError` kind `'invalid'→invalidParams`、`'internal'→internalError`；ACP SDK 的 `RequestError` 原样抛；其余 `internalError('prompt was not queued: …')`。
7. 成功与「准入被 cancel」都走 `settleAfterQuiescence(inflight)`，响应 `await completion.promise` 得 `stopReason`。

结算（settleAfterQuiescence 尾部）：等 `admissionDone` → 等静止（agent idle + 子代理树排空）→ 排空 `outputTail` → 定 stopReason：`agentError` 有值→reject(`turn failed: …`)；`endReason` 缺失→resolve `'cancelled'`；`endReason.kind==='error'`→reject；否则 `resolve(turnEndToStopReason(endReason))`。`inflight.outputError`（更新投递失败）参与结算——输出流断了不会假装成功。

其余成员：`owns/ownsSession`（身份比较拒绝同 id 冒名）；`configOptions/setConfig`（见 6.6）；`topologyChanged`（路由集变了使缓存的选项失效）；`onSessionEvent/onInboxClaimed/onAgentError/onAgentStatus`（见 6.5）；`drainUpdates`（审批桥用它排空在途输出）；`close(detail)`。

`cancel`（`packages/acp/acp/src/session.ts:AcpSession.cancel+0`）：有 in-flight → `cancelPrompt('ACP prompt cancelled')`；**没有** in-flight → `agent.cancel({kind:'user'})`——ACP 客户端也能打断非 prompt 的自主工作（如 goal 续跑）。

### 6.4 内容准入与图片（content.ts）

`packages/acp/acp/src/content.ts:admitAcpPrompt+0`：两遍法——先全量校验所有块，全过了才重建/入库（半途失败不留半截消息）。

- 文本块直传；`resource_link` 渲染成文本行（模型看得见链接，不当附件）。
- `audio` → `'audio prompt content is not supported'`；`resource` → `'embedded resource prompt content is not supported'`；未知类型 → `'unsupported ACP prompt content'`。
- 图片：`IMAGE_MEDIA_TYPES` 只认 png/jpeg/webp/gif；`decodeImage` 要求 **canonical base64**（正则 + `Buffer.from(…, 'base64')` 往返回写必须逐字符相等——拒 padding 变体、拒别名）；`assertImageRoute` 用 `llm.resolveModelInfo` 确认当前路由 `inputModalities` 含 `'image'`，否则 `model "X" does not declare image input`（kind `'invalid'`）。
- `supportsAcpImagePrompts` 在 ACP `initialize` 时探测一次，决定 `promptCapabilities.image` 报不报 true。
- 所有失败经 `AcpContentError{kind:'invalid'|'internal'}`（`packages/acp/acp/src/content.ts:AcpContentError+0`）上浮，由 session 侧映射成 JSON-RPC invalid/internal。

### 6.5 committed 事件 → ACP 更新（updates.ts + session 串行）

`onSessionEvent`（`packages/acp/acp/src/session.ts:AcpSession.onSessionEvent+0`）把每类事件挂到 `outputTail` promise 链上，**严格串行**投递（更新顺序=事件提交顺序）：

| 事件 | 投影 |
|---|---|
| `turn/start`（in-flight 匹配 turn） | `inflight.turn=event.data.turn`；`endReason` 重置 |
| `assistant/message` | `assistantUpdates(ctx, session, event)`（`packages/acp/acp/src/updates.ts:assistantUpdates+0`）逐条 `session/update`：reasoning 块（非空）→`agent_thought_chunk`，其余经 `assistantBlockToAcp`→`agent_message_chunk`（文本/图片）；若 usage+contextWindow+tokenMeter 齐备追加 `usage_update{used,size}`。转换失败记入 `inflight.outputError` + warn |
| `tool/call` | `toolCallUpdate`：`tool_call`，`kind:'other'`，`rawInput=parseToolArguments(arguments)`（JSON.parse 失败保留原字符串——客户端至少能显示原文） |
| `tool/result` | `toolResultUpdate`：`tool_call_update`，`status = isError?'failed':'completed'`，内容取结果文本 |

`turn/end` 的 `endReason` 记进 inflight；`agent/status` 到 idle 触发结算。停止原因映射在 `packages/acp/acp/src/codec.ts:turnEndToStopReason+0`：

| TurnEndReason.kind | ACP StopReason | 理由 |
|---|---|---|
| `completed` | `end_turn` | 正常终局 |
| `max-tokens` | `max_tokens` | 预算截断 |
| `aborted` | `end_turn` | hook/他方中止算「普通静止」；`cancelled` 专属显式取消 |
| `interrupted` | `cancelled` | 用户打断 |
| `blocked` / `error` | `end_turn` | 归入普通静止（错误另有 agentError 通道 reject） |
| 其余（merge-extensible，如 seed-only `forked`） | `end_turn` | 默认兜底 |

### 6.6 模型控制与 MCP 挂载

`AcpModelControl`（`packages/acp/acp/src/model-control.ts:AcpModelControl+0`）：标准 configOption 两个——`model`（category `'model'`）与 `reasoning_effort`（category `'thought_level'`）；`PROVIDER_DEFAULT_REASONING_VALUE=''`（「跟 provider 默认」是显式值不是缺省）。`options()`/`set()` 经一条 tail promise 串行（客户端连点不互踩）；`state()` 把 `llm.listProviders`×models 展开成 choices，某路由解析失败降级 `routeAvailable=false` 而不是报错。非法值三枚硬错：`unknown session config option: X` / `unknown model option: X` / `unknown reasoning effort for provider/model: X`。

`mountAcpMcpServers`（`packages/acp/acp/src/mcp.ts:mountAcpMcpServers+0`）：ACP 客户端给的每个 MCP server 逐个 `agentCtx.plugin(McpClient, config)` 挂进**该会话**（会话级，不污染宿主）。校验：stdio 型 `command` 必须绝对路径；`env` 用 `Object.create(null)` 原型防污染、NUL 与空名拒绝；http 型只认 `type:'http'`；server 名规范化——合法 `[A-Za-z0-9_-]{1,32}` 直通，否则 NFKD slug（截 20）+ sha256 前 8 位；启动失败 `failOnStartupError:true`（配错就报错，不静默降级）。任一非法 → `mcpServers[i] is invalid: <detail>`（`AcpMcpConfigError`，index.ts 映射 `invalidParams`）。

---

## 7. 错误与边界对照表

| 场景 | SDK 侧 | ACP 侧 |
|---|---|---|
| 未 initialize 就请求 | `SDK server is not initialized` | 桥方法 `invalidParams`/`internalError` |
| 会话 id 撞车 | `SDK session is already open or opening: X`（prompt 路径是 `getOrCreateSession` 去重） | `'session is already active: X'` / `'a prompt is already in flight for this session'` |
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

## 8. 与其他专题的关系

- **会话事件从哪来、通知转的是什么**：`session.event` 里的每一条是内核 committed 事件——见 [`数据平面专题`](./数据平面专题.md)。
- **`subagent.started/finished` 与 `drainDescendants/waitForTreeWork` 的原主**：见 [`子代理与协作专题`](./子代理与协作专题.md)；ACP 桥用结构接口 `SubagentLifecycle` 解耦（不 import subagent 包）。
- **`session/query` 的四条原生命令**（/compact /permission /plan /goal）本体：分别见 [`会话检索与压缩专题`](./会话检索与压缩专题.md)、[`设置凭证与交互专题`](./设置凭证与交互专题.md)、[`计划目标与交付物专题`](./计划目标与交付物专题.md)。
- **MCP 挂载语义**（stdio/http、failOnStartupError）：见 [`MCP与连接器专题`](./MCP与连接器专题.md)。
- **profile 与插件加载**（`--profile sdk`、`--patch`）：见 [`插件管理专题`](./插件管理专题.md) 与 `docs/sourceReader/05`。
