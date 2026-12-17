# MCP 与连接器专题 · 外部能力接入（MCP 桥接、服务器管理、第三方 CLI 连接器）

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）
> 范围：讲透「把外部世界接进模型」的两条路——**MCP（Model Context Protocol）桥接**：`mcp-client` 连接监管与工具桥、`mcp-manager` 双来源对账、`mcp-resources` 资源共享工具、`mcp-account` 账号呈现；**第三方 CLI 连接器**：`cli-account` 与 `upstream-skills` 两个宿主服务，以及 Feishu/WeCom/DingTalk/Notion/Linear/Tencent 系列插件。**明确不覆盖**：工具注册表与执行管线（见 [`工具系统专题`](./工具系统专题.md)）、附件准入（见 [`存储与附件专题`](./存储与附件专题.md)）、凭证存储本身（见 [`设置凭证与人机协作专题`](./设置凭证与人机协作专题.md)）。
> 读完能回答：MCP 工具为什么叫 `mcp__docs__search` 而不是 `search`？同一台机器上两个 Agent 为什么能用同一个 `serverName`？服务器崩溃后工具会怎样、什么条件下才「彻底放弃」？为什么服务端说「会话过期」时这次调用不会被当成成功？两个 MCP 服务器为什么不能共用一把 OAuth 凭证？连接器的「已安装」和「已授权」为什么是两件事？

---

## 0. 结论速览（30 秒版）

- **MCP 工具的稳定身份是 `(serverName, rawName)`**，模型看到的公开名是 `mcp__<serverName>__<rawName>`；一旦因字符替换或超过 64 字符而被「有损」归一，就追加 12 位 SHA-256 前缀，**保证不同身份永不同名**。公开名**从不反向解析**回 rawName——rawName 只在上线报文里用。
- **`serverName` 的预留是按作用域做的**：`activeServerNames` 是 `WeakMap<object, Set<string>>`，key 是注册作用域。所以「全局实例 + 某个 Agent 内的实例」互斥，而「两个不同 Agent 各用一个同名服务器」合法。
- **工具同步是两阶段提交**：先抓取并构造完整的新一代定义（失败不动旧的一代），再在**提交点**重新判断「这一代是否还有资格发布」，通过才销毁旧的、注册新的；注册中途冲突则**整体回滚**，模型只会看到「完整一代」或「一代都没有」。
- **重连是「一次故障一个预算」**：连续失败次数翻倍退避，一旦连接稳定存活超过 `maxDelayMs` 就**重置预算**——这样「偶发抖动」不会累积成放弃，而「连上就崩」的服务器仍会耗尽 `maxAttempts` 并**注销工具**。
- **「会话过期」不等于「调用失败」**：服务端表示不再认识这个会话时，连接会保留到重连延迟结束，被拒的那次调用**可能在新的连接上重发一次**；如果重发没结果，报的是「本次未执行」而不是「执行了但失败」。
- **OAuth 与手写 `Authorization` 头互斥**，加载期就拒绝；同一次对账里两把 OAuth 凭证共用 `credentialKey` 也拒绝。
- **管理器有两个来源**：可配置的 `Config.servers`（Settings 可写）与插件 `register()` 贡献的条目。任一侧变化都触发对账：新增挂载、删除/禁用卸载、条目变了重建。
- **清理失败会「锁住」一个服务器名**：`retainCleanupFailure` 记住第一份诊断与最严格的 `closeConfirmed`，此后该条目状态为 `failed/cleanup`，**替换被阻断直到 Host 重启**。
- **探测与挂载是两条路**：`probe` 连上、读身份、列工具、关掉，**不注册任何工具、不预留 `serverName`**；预期内的失败以「阶段分类的返回值」呈现而不是抛异常。
- **连接器的两件事是分开的**：`prepare` 负责「东西到位没」（CLI 可执行文件 / 上游技能包），`account` 负责「授权了没」。前者没到位时，CLI 路径**不进模型运行时上下文**。

---

## 1. 生产视角：一次 MCP 工具调用、一次重连、一次连接器授权

### 1.1 参与者、真实入口与前置条件

| 参与者 | 真实入口 | 前置条件 | 产出 |
|---|---|---|---|
| 宿主（`cordis.yml`） | `mcp-client` 插件行 | `tools` 服务可用 | 一个服务器实例 + 一组 `mcp__*` 工具 |
| 宿主（`cordis.yml`） | `mcp-manager/server` 插件行 | `mcpManager` 可用 | 一条注册条目（行被禁用即卸载） |
| 宿主（`cordis.yml`） | `mcp-manager` 插件行 + `servers` 字典 | `tools` 可用 | 一队受管服务器 + `ctx.mcpManager` |
| 模型 | `mcp__<server>__<raw>` 工具调用 | 该工具已注册 | MCP `tools/call` 结果 |
| 模型 | `list_mcp_resources` / `list_mcp_resource_templates` / `read_mcp_resource` | `mcpResources` 可用且该作用域有提供者 | 资源 JSON |
| 管理面 | `mcpManager.watch()`（Remote stream） | 管理器存活 | 服务器列表流 |
| 管理面 | `mcpManager.restart(name)` / `probeFromClient(name, signal)` | 条目存在、清理完整 | 重启完成 / 探测结果 |
| 用户 | 连接器页的 connect / sign-out / retry | 对应插件已加载 | 账号状态变化 |
| 模型 | `feishu`/`wecom` 等 CLI 的绝对路径 | `prepare` 已完成 | 运行时上下文里的一段文本 |

前置条件里最容易被忽略的是**作用域**。`mcp-client` 的 `serverName` 预留、`mcp-resources` 的提供者注册、`toolLoading: 'on-demand'` 的加载器，全部以「注册作用域」为单位；因此同一个 `serverName` 能不能出现两次，取决于两次注册是否落在同一个作用域里。

### 1.2 生产主流程图与环节小结

```mermaid
flowchart TD
  A[cordis.yml 或 mcpManager.register] --> B{走哪条路}
  B -->|mcp-client 插件行| C[apply: 校验 OAuth 与 Authorization 互斥]
  C --> D[加载期解析重连策略, 非法即拒绝本实例]
  D --> E[effect: 预留 serverName + 注册状态格]
  E --> F{上一代清理是否完整?}
  F -->|不完整| F1[抛 previous connection cleanup is incomplete; restart the Host]
  F -->|完整| G[startConnection: 微任务起首次连接]
  G --> H{连接 + 首次工具同步}
  H -->|成功| I[注册 mcp__server__raw 工具, 状态 connected]
  H -->|失败且 failOnStartupError| H1[抛错, Cordis 回滚该实例]
  H -->|失败| H2[按策略退避重试 / 等待凭证 / 等待授权]
  I --> J{服务端列工具变化}
  J -->|是| K[重新同步: 抓取 -> 提交点判断 -> 交换]
  K --> L{注册冲突?}
  L -->|是| L1[整体回滚为零工具 + 报 MCP_TOOL_REGISTRATION_FAILED]
  L -->|否| M[新代生效]
  I --> N{连接断开}
  N -->|普通断开| O[关闭该代 -> 退避重连]
  N -->|服务端说会话已过期| P[保留该代, 延迟结束后释放 -> 重连]
  P --> Q[被拒的调用在新连接上重发一次]
  B -->|mcp-manager 插件行| R[manager.register: 校验 -> 存进 registrations]
  R --> S[对账: 新增挂载 / 删除卸载 / 变更重建]
  B -->|连接器插件| T[cliAccounts.register 或 upstreamSkills.register]
  T --> U{prepare 就绪?}
  U -->|否| U1[CLI 路径不进运行时上下文, 显示未安装]
  U -->|是| V[账号操作逐个执行, 页面显示状态]
```

图中三处值得单独说明。第一处是「清理不完整就拒绝挂载」——它把「上一代的传输到底关没关」这个不确定状态挡在门外，而不是带着泄漏继续跑。第二处是「提交点重新判断资格」：抓取工具列表是最慢的一步，期间这一代可能已被放弃（启动预算耗尽、连接关闭），所以交换前必须再问一次。第三处是会话过期分支：它与普通断开走**不同的关闭时机**，这个差异正是「调用不会被误判成成功」的来源。

### 1.3 输入、处理环节、输出与接收方

| 环节 | 输入 | 处理 | 输出 | 接收方 |
|---|---|---|---|---|
| 配置解析 | `StdioConfig` / `StreamableHttpConfig` | `Config` 联合类型按 `transport` 分派，失败只报**具体字段**而不是整个联合 | 带默认值的配置 | `apply` |
| 名字预留 | `serverName` | 查作用域内的 `Set<string>` | 预留成功或抛错 | 该实例 |
| 连接 | 配置 + 重连策略 | 起 `Client`、解析模板、连接、列工具 | 连接代 + 工具映射 | 工具注册表 / 加载器 |
| 工具调用 | 模型参数 | 校验 → `callTool` → 校验结构化输出 | `McpResult` 或错误 | 模型 |
| 资源调用 | 服务器名 + 方法 | 分派到当前代的 `resources/list`/`read` | JSON | 模型 |
| 管理读取 | 无 | 配置条目 + 注册条目 + 保留记录 | `McpManagedServerView[]` | 管理面 |
| 探测 | 条目 | 解析模板 → 连接 → 列工具 → 关闭 | 阶段分类的结果 | 管理面 |
| 连接器授权 | 操作类型 | 逐条执行 CLI 命令，仅保留最后一条命令与退出码 | 操作视图 | 连接器页 |

注意「工具调用」这一行的输出形态：成功时返回规范化的 `{ content, structuredContent? }`，失败时**抛错**让工具运行时把它变成 `isError` 结果。这条分界很关键——如果桥接把 `isError` 当成正常返回值，模型就看不到失败信号。

### 1.4 业务分支、异常表现、重复操作与边界

| 情形 | 表现 | 之后还能用吗 |
|---|---|---|
| 同一作用域内重复 `serverName` | `mcp-client: serverName "..." is already in use by another mcp-client instance — pick a unique serverName in cordis.yml` | 改配置 |
| 服务端把同一个工具列两次 | `server listed tool "..." more than once — invalid tool list` | 修服务端 |
| 工具名撞上按需加载器的名字 | 该工具被**跳过**并记一条 warn，其余照常注册 | 能 |
| 注册中途出现外部同名注册 | 整体回滚（零工具）+ `MCP_TOOL_REGISTRATION_FAILED`，连接代被判失败 | 重连后重试 |
| 输出不符合服务端声明的 schema | `MCP_INVALID_RESULT` | 能，属服务端问题 |
| 服务端要求 task 型执行 | `MCP_UNSUPPORTED_TASK_EXECUTION` | 不能，桥接不支持 |
| 重连关闭时 `reconnect.enabled = false` | 已注册的工具此后**调用即失败**，直到 HMR 重载或重启 | 需重载 |
| 重连耗尽 `maxAttempts` | 工具被注销，状态 `failed/gave-up` | 需重载或重启 |
| 清理不完整 | 条目状态 `failed/cleanup`，替换被阻断 | 需重启 Host |
| 同一 `credentialKey` 被两个条目使用 | `servers.<name>: OAuth credentialKey is already assigned to another server` | 改配置 |
| 连接器 `prepare` 未完成 | CLI 路径不进运行时上下文，页面显示未安装 | 完成后自动就绪 |

「重复操作」的语义值得单列：`mcpManager.register` 的 disposer **幂等**，重复调用不会二次触发对账；`watch` 是流，中断只结束该条流；`signOut` 在清理不完整时**保留本地授权**并拒绝——宁可留着也不删到一半。

### 1.5 一次真实操作示例

以「接入一个 stdio MCP 服务器 `docs`，然后服务器崩溃后自愈」为例：

1. **配置**：`cordis.yml` 加一行 `mcp-client`，`transport: stdio`、`serverName: docs`、`command: npx`、`args: [...]`、`toolLoading: 'eager'`。
2. **加载**：`apply` 先查 OAuth 与 `Authorization` 头互斥（本例不涉及），再在加载期解析重连策略——`initialDelayMs` 必须 ≤ `maxDelayMs`，否则这一行直接失败，不会带着坏策略启动。
3. **预留与状态**：effect 里预留 `docs` 这个 `serverName`，并注册状态格。
4. **首次连接**：`startConnection` 在微任务里起首次尝试。成功后工具以 `mcp__docs__*` 出现，状态 `connected`。
5. **崩溃**：子进程退出，`onclose` 触发，连接代被关闭（`closeConfirmed` 为真），按策略退避 500ms 重试。
6. **自愈**：第二次连上，重新列工具并同步，日志出现 `reconnected and re-synced tools (attempt 1/10)`。
7. **反例**：如果子进程每次连上 100ms 就崩，`maxDelayMs` 是 30s，稳定窗口永远达不到，预算持续累加，第 11 次后放弃并**注销全部 `mcp__docs__*` 工具**——模型此时看不到这些工具，而不是看到一堆必然失败的入口。

---

## 2. 开发视角：代码在哪、怎么实现

### 2.1 实现地图：包、入口、核心源码与测试

| 包 | 角色 | 关键源码 |
|---|---|---|
| `packages/mcp/mcp-client` | 单服务器桥接：连接监管、工具桥、按需加载、OAuth、探测 | `index.ts`(217)、`connection.ts`(556)、`tools.ts`(725)、`host.ts`(128)、`config.ts`(98)、`tool-loading.ts`(175)、`probe.ts`(123)、`oauth.ts`(337)、`status.ts`(181)、`templates.ts`(80)、`credentials.ts`(128) |
| `packages/mcp/mcp-manager` | 多服务器对账与生命周期 | `index.ts`(662)、`entry.ts`(77)、`server-row.ts`(64)、`types.ts`(51) |
| `packages/mcp/mcp-resources` | 作用域化的资源共享工具 | `index.ts`(132)、`tools.ts`(68)、`render.ts`(24) |
| `packages/mcp/mcp-account` | 连接器的 MCP 账号在插件页呈现 | `index.ts`(52)、`account.ts`(226)、`locales.ts`(238) |
| `packages/connector/cli-account` | 第三方 CLI 与账号的宿主服务 | `index.ts`(128)、`runtime.ts`(229)、`executor.ts`(248)、`context.ts`(79)、`types.ts`(194) |
| `packages/connector/upstream-skills` | 上游技能包下载与发布 | `index.ts`(281)、`archive.ts`(175) |
| `packages/connector/{feishu,wecom,dingtalk,notion,linear,tencent-docs,tencent-meeting}` | 具体连接器插件 | 各自 `index.ts` + `account.ts` + `presentation.ts` + `locales.ts` |

分层是同构的：**桥接包（一个服务器）→ 管理包（一队服务器）→ 呈现包（页面）**；连接器侧是 **宿主服务（CLI 与技能）→ 连接器插件（一个厂商）→ 呈现（文案与页面）**。

### 2.2 技术前置条件：配置、依赖、初始化、顺序与权限

**`mcp-client.apply` 的六步顺序是有意为之**，任何一步换位都会改变失败语义：

1. `hasOAuthWithAuthorizationHeader` 互斥检查——在最前面，因为这是**配置矛盾**，与连接无关。
2. `McpOAuthCredentials` 构造（仅 streamable-http 且配了 oauth）。
3. `resolveReconnectPolicy`——**加载期 fail loud**，注释写明即使程序化构造绕过了 Schema 归一化，也要在这里重新判一遍默认值与边界。
4. effect 里预留 `serverName` 并注册状态格。
5. 检查上一代清理结果：`!closeConfirmed || cleanupError !== undefined` 就抛「restart the Host」。
6. `startConnection` 后注册 `internal/plugin` 卸载钩子与 `ctx.effect(() => dispose)`，最后 `await connection.ready`。

`apply` **必须是显式 `async`**：源码注释说明 Cordis 会把「带 prototype 的普通函数」当构造函数，返回的 Promise 不会被当成启动工作。这是一条只在特定写法下才暴露的坑。

**`inject` 与配置**：`mcp-client` 只注入 `tools`；`mcp-manager` 只注入 `tools`（它通过自己创建的 `McpClientHost` 访问桥接能力）；`mcp-resources` 注入 `tools`，并对 `systemPrompt` 用 `ctx.inject` 惰性注册；`mcp-account` 注入 `mcpManager` 与 `connectorAccounts`；`cli-account` 注入 `subprocess` 与 `systemPrompt`。

**`McpClientHost` 持有自己的 `ownerContext`**，注释说明了原因：服务方法的 `this.ctx` 是**调用者**的 context，而实例、探测、授权拥有者必须跑在 host 之下，随 host 一起结束。这是「派生而非借用」的一条实例化。

### 2.3 真实调用链与关键源码锚点

```mermaid
sequenceDiagram
  participant P as cordis.yml 插件行
  participant A as mcp-client.apply
  participant S as startConnection
  participant T as syncTools
  participant R as ctx.tools
  participant M as 模型
  P->>A: apply(ctx, config)
  A->>A: 互斥检查 + 重连策略 + 预留 serverName
  A->>S: startConnection(ctx, config, policy, status, oauth)
  S->>S: 微任务起首次 connectGeneration
  S->>T: enqueueSync(record)
  T->>T: 抓取 tools/list, 构造新一代
  T->>T: eligible() 提交点判断
  T->>R: registrar.register(每个定义)
  T-->>S: 新一代 disposers + sends
  S->>S: status = connected, ready.resolve()
  M->>R: 调用 mcp__docs__search
  R->>T: createExecutor 的 call
  T->>T: callTool -> 校验 structuredContent
  T-->>M: McpResult 或抛错
```

调用链上承载语义的三处：`enqueueSync` 把每次同步串到 `syncChain` 上（同步永不 reject，错误在 `run` 上抛出），`eligible()` 是**提交点的唯一闸门**，`opts.recovery.publish(sends)` 把「这一代每个 raw 名的发送函数」交给监管者，供 `sendAgain` 使用。

### 2.4 字段、转换、状态、持久化与响应

**公开名派生**（`publicToolName`）：干净情况是 `mcp__<serverName>__<rawName>` 原样；只要发生字符替换（非法字符 → `_`）或超过 64 字符，就取 `sha256(serverName\0rawName)` 前 12 位十六进制，拼成 `前段_哈希`。注释点明这是**确定性纯函数**，所以同一身份永远得到同一名字。

**连接状态机**：`connecting` → `connected` → （断开）`reconnecting` → `connected` 或 `failed`；另有 `waiting-credentials`、`waiting-authorization`、`disabled`、`closed`。`reconnecting` 这个状态**有双重含义**：出现在尝试之前表示「正在等延迟」，出现在尝试之后表示「这次尝试失败了」——`replacement()` 正是靠这个区分来判断该不该结算。

**MCP 结果到模型内容的转换**：

| 上游字段 | 处理 | 模型侧表现 |
|---|---|---|
| `content` 文本块 | `extractText` 拼接 | 文本 |
| `content` 图像块 | 解码 → 准入 → 存附件 → 回填 `attachment` 引用 | 可读的图像内容块 |
| `isError: true` | 抛 `MCP_TOOL_ERROR` | 工具失败结果 |
| `structuredContent` | 校验声明的输出 schema | 通过则保留，不通过报 `MCP_INVALID_RESULT` |

图像路径值得注意：`createMcpToolDefinition` 用 `WeakMap<ToolExecution, PreparedProjection>` 暂存「这次执行准备好的投影」，等工具运行时带着结果回调 `projectContent` 时才交出——并且**校验结果值是否仍是当初那个**（`isDeepStrictEqual`），不一致就不投影。这避免了「异步准备的内容被错误地挂到另一次执行上」。

### 2.5 核心机制、分支、失败处理与必须保持的规则

#### 2.5.1 两阶段工具同步与提交点

`syncTools` 的注释把两阶段写得很清楚。**抓取阶段**完全不动注册表：列工具、按公开名去重（同一公开名出现两次直接抛）、跳过与按需加载器同名的工具、为每个工具编译输出校验器。**交换阶段**先问 `eligible()`——注释明确「上面的列工具是最慢的 await，放弃可能在这期间发生；状态只在提交点发布，否则完全不发布」；通过后才逐个 `dispose()` 旧的一代，再注册新的一代。

注册中途失败的处理是**整体回滚**：把所有已注册的 disposer 都调一遍，记一条 error，抛 `McpToolRegistrationError`，监管者据此关闭这个失败的连接代。这样模型看到的永远是「完整一代」或「一代都没有」，不会出现半个工具集。

#### 2.5.2 一次故障一个预算

`scheduleReconnect` 的算术值得记住：

- 若这次是「掉线」（有 `connectedAt`）且**存活时间 ≥ `maxDelayMs`**，先把 `failedAttempts` 归零——这就是「稳定窗口」。
- 然后 `failedAttempts++`；超过 `maxAttempts` 就放弃并注销工具。
- 否则延迟 `min(maxDelayMs, initialDelayMs * 2^(attempt-1))`，状态置 `reconnecting` 并带上 `nextRetryAtMs`，定时器 `unref()`（不让它拖住进程退出）。

源码注释给出的设计意图是：一次故障共享一个预算，稳定过一次就开新预算；因此「偶发抖动」不会累积成放弃，而「连上就崩」的服务器——**即使每次都能短暂连上**——仍会耗尽上限，而不是永远重启下去。

#### 2.5.3 会话过期：为什么这次调用不算成功

这是整套里最反直觉的一段。当 `client.onerror` 表明服务端不再认识这个会话（`sessionRejected`）时：

1. 记录该代 `expired = replacement()`——`replacement()` 会一直等到下一次连接成功，把新一代的 `sends` 交出来。
2. `scheduleReconnect('server session expired', ...)` 安排重连。
3. **额外**再设一个定时器，到点只做 `release(record)`（关闭该代）；注释说明「不跟着重连走，这样被拒的那次请求以自己的错误结束，而不是关闭原因」。

于是那次被拒的调用拿到的是 `McpSessionRefused`（`MCP_SERVER_UNAVAILABLE`，文案是「本次未执行，重连后新调用可能成功」），工具定义里的 `call` 捕获它后走 `sendAgain`：等新一代连上、用**同一个 raw 名与同一份参数**再发一次；若超时、取消或新一代没列这个工具，就把原来的 `McpSessionRefused` 原样抛出。

这条链的意义是**语义诚实**：服务端说「我不认识这个会话」时，请求确实可能没跑；报告「本次未执行」比报告「执行失败」更准确，重发也比让用户手动重试更省事——但只有一次机会，且前提是新一代确实列出了这个工具。

#### 2.5.4 清理不完整会阻断替换

`retainCleanupFailure` 把结果合并成 `{ ...result, ...record.failure, closeConfirmed: result.closeConfirmed && record.failure?.closeConfirmed !== false }`——第一份诊断保留，`closeConfirmed` 取**逻辑与**（任一为假即为假）。一旦 `record.failure` 存在，`reconcileOnce` 就跳过这个条目不再挂载，`remount` 也直接抛「restart the Host」。

设计取舍是：一个没关干净的传输会占着端口、子进程或会话，带病重启只会制造两个都不知道对方存在的实例。所以宁可停在这里等人重启。

#### 2.5.5 按需加载把工具放进「Agent 自己的作用域」

`toolLoading: 'on-demand'` 时，同步阶段**不注册服务器自己的工具**，只发布一个加载器（raw 名 `load_tools`），由它向模型列出一份带描述截断的目录；某个 Agent 显式加载后，那些工具才注册进**该 Agent 的作用域**。这意味着两件事：目录里的名字与真正注册的名字是同一套 `publicToolName`；换一代时，加载器会**把每个 Agent 已加载且新一代仍提供的工具重新注册一遍**。

#### 2.5.6 管理器的双来源与对账

`reconcileOnce` 的三段：先卸载「条目消失、条目变了、或已被退役」的记录；再清理没有对应条目的陈旧状态；最后按条目挂载或标 `disabled`。`mount` 里还有两道保险：入口再比对一次条目是否仍是同一份（`deepEqualJson`），以及 `ready` 之后若记录已被退役就不发布任何状态。

`entriesChanged` 与 `enqueue` 保证生命周期操作**串行**：`this.tail` 永不 reject（每个 enqueue 都吞掉自己的结算），所以一次失败不会卡住后面所有操作。

#### 2.5.7 连接器的「东西到位」与「授权到位」

`cliAccounts.register` 的文档把两件事分得很清楚：带 `prepare` 步骤时，**该步骤报告缺东西期间 CLI 路径不进运行时上下文**；而每次 `check` 都先跑一遍 `prepare`；若一次 `check` 开始时什么都不缺，就把「prepare 留下的未就绪账号」替换成注册时给的初始账号。

`CliAccountRuntime` 同一时刻只跑**一个**账号操作，观察者只读；失败时只保留**最后一条命令与其退出码**（`failureDetails`），因为异常与原生输出里可能带凭证。

### 2.6 配置表与异常对照表

| 配置键 | 默认 | 作用 |
|---|---|---|
| `serverName` | 必填 | `[A-Za-z0-9_-]{1,32}`，同作用域唯一，决定工具命名空间 |
| `toolCallTimeoutMs` | `60000` | 单次工具调用 / 资源请求预算 |
| `startupTimeoutMs` | 不设上限 | 一次连接尝试 + 首次工具同步的预算 |
| `closeTimeoutMs` | `5000` | 关闭传输与本地清理的预算 |
| `expandTemplates` | `false` | 运行时展开 `${credential:…}` 并从诊断里抹掉解析值 |
| `failOnStartupError` | `false` | 首次连接失败是否让插件激活失败 |
| `maxInstructionBytes` | `32768` | 服务端 instructions 的 UTF-8 上限，超出报 `MCP_INSTRUCTIONS_TOO_LARGE` |
| `reconnect.enabled` | `true` | 断线是否自动重连 |
| `reconnect.initialDelayMs` | `500` | 首次退避延迟，逐次翻倍 |
| `reconnect.maxDelayMs` | `30000` | 退避上限，同时是「稳定窗口」长度 |
| `reconnect.maxAttempts` | `10` | 一次故障的连续失败上限 |
| `toolLoading` | `'eager'` | `on-demand` 改为加载器 + Agent 作用域注册 |
| `catalogDescriptionMaxLength` | `160` | 按需加载目录里每个工具摘要的长度上限 |
| `startupTimeoutMs`（管理器条目） | `30000` | 管理器 schema 给条目的启动预算 |

| 错误码 / 消息 | 来源 | 触发 |
|---|---|---|
| `MCP_SERVER_UNAVAILABLE` | 工具桥 | 连接代已关闭或服务器断开 |
| `MCP_TOOL_ERROR` | 工具桥 | 服务端返回 `isError: true` |
| `MCP_INVALID_RESULT` | 工具桥 | 结果不符 `CallToolResult` 或声明输出 schema |
| `MCP_UNSUPPORTED_TASK_EXECUTION` | 工具桥 | 工具要求 task 型执行 |
| `MCP_INSTRUCTIONS_TOO_LARGE` | 连接监管 | instructions 超过 `maxInstructionBytes` |
| `MCP_TOOL_REGISTRATION_FAILED` | 工具桥 | 交换阶段注册冲突并已整体回滚 |
| `MCP_CONNECTION_CLOSED` | 连接监管 | 会话过期释放时的关闭原因 |

### 2.7 验证方式与可观察结果

- **验命名**：把 `serverName` 设为 32 字符、raw 名设为 64 字符，公开名应带上 `_<12 位十六进制>`；改 raw 名重跑，后缀应变化。
- **验作用域**：在同一个 Agent 作用域内配两个同名 `serverName`，第二个应抛「already in use」；换成两个不同 Agent 则都应成功。
- **验两阶段**：让服务端在列工具时返回重复名，旧一代工具应**仍在**且连接被判失败重连——证明抓取阶段没有动注册表。
- **验稳定窗口**：让服务器稳定运行超过 `maxDelayMs` 再断开，日志里的 attempt 应从 1 重新开始。
- **验会话过期**：服务端拒绝会话后，被拒调用应报「本次未执行」，随后重连成功并出现重同步日志。
- **验清理阻断**：人为让关闭超时，条目状态应变成 `failed/cleanup`，`restart` 应抛「restart the Host」。
- **验探测不预留**：对一个正在运行的 `serverName` 执行探测，应成功且不影响运行中的实例。

### 2.8 后续引用与修改联动清单

| 改动 | 必须同步 |
|---|---|
| 改公开名派生规则 | `publicToolName` 的注释契约、按需加载器与目录、以及所有已写进提示词的 `mcp__*` 名 |
| 加一个连接状态 | `McpConnectionStatus` 联合、`status.update` 各处、`replacement()` 的结算判定、管理器 `currentStatus` 的兜底 |
| 改重连语义 | `resolveReconnectPolicy`、`RECONNECT_DEFAULTS`、`ReconnectSchema`、文档 |
| 改同步的两阶段 | `syncTools` 的 `eligible` 与回滚路径、`McpToolRegistrationError`、监管者的 `lost` |
| 加一条管理器来源 | `entries()`、`reconcileOnce`、`validateEntries`（跨来源的名字冲突也要在这里拒绝） |
| 改清理失败策略 | `retainCleanupFailure` 的合并语义、`mount` 的跳过条件、`remount` 的拒绝 |
| 加一个连接器 | 连接器插件 `index.ts` + `presentation.ts` + `locales.ts`；CLI 走 `cliAccounts`，技能走 `upstreamSkills` |
| 改 `prepare` 语义 | `CliAccounts.register` 的文档、`CliAccountRuntime` 的 `check` 前置、运行时上下文的注册/撤销 |

---

## 3. 证据、缺口与源码索引

### 3.1 本篇锚点总表

**mcp-client 入口与配置**

- `packages/mcp/mcp-client/src/index.ts:apply+0` — 六步启动顺序、互斥检查、清理前置、`await ready`。
- `packages/mcp/mcp-client/src/index.ts:name+0` — 插件名与 `inject`。
- `packages/mcp/mcp-client/src/index.ts:Config+0` — 两种传输的联合配置。
- `packages/mcp/mcp-client/src/config.ts:SERVER_NAME_PATTERN+0` — `[A-Za-z0-9_-]{1,32}` 与「低于公开名预算」的理由。
- `packages/mcp/mcp-client/src/config.ts:StdioSchema+0` — stdio 字段与默认值。
- `packages/mcp/mcp-client/src/config.ts:StreamableHttpSchema+0` — HTTP 字段与默认值。
- `packages/mcp/mcp-client/src/config.ts:hasOAuthWithAuthorizationHeader+0` — OAuth 与手写头互斥（大小写不敏感）。

**宿主与连接监管**

- `packages/mcp/mcp-client/src/host.ts:McpClientHost+0` — 私有 `ownerContext` 的理由。
- `packages/mcp/mcp-client/src/host.ts:validate+0` — 名字、字段、模板、重连、OAuth 五类校验。
- `packages/mcp/mcp-client/src/host.ts:mount+0` — 在自己的 fiber 下挂载，返回 `ready`/`dispose`。
- `packages/mcp/mcp-client/src/host.ts:probe+0` — 探测入口。
- `packages/mcp/mcp-client/src/host.ts:authorization+0` — OAuth 授权拥有者。
- `packages/mcp/mcp-client/src/connection.ts:startConnection+0` — 监管主函数：同步、重连、会话过期、凭证刷新、资源分派、dispose。
- `packages/mcp/mcp-client/src/connection.ts:resolveReconnectPolicy+0` — 加载期重新判定默认值与边界。
- `packages/mcp/mcp-client/src/connection.ts:RECONNECT_DEFAULTS+0` — 500 / 30000 / 10 / true。
- `packages/mcp/mcp-client/src/connection.ts:ReconnectConfig+0` — 四项可配置字段。
- `packages/mcp/mcp-client/src/probe.ts:probeServer+0` — 不注册、不预留的一次性探测。
- `packages/mcp/mcp-client/src/status.ts:McpConnectionStatusHandle+0` — 跨重载存活的状态格与 `registers`。

**工具桥**

- `packages/mcp/mcp-client/src/tools.ts:publicToolName+0` — 确定性派生与哈希后缀。
- `packages/mcp/mcp-client/src/tools.ts:syncTools+0` — 抓取 / 交换两阶段与整体回滚。
- `packages/mcp/mcp-client/src/tools.ts:createMcpToolDefinition+0` — 执行器与延迟投影。
- `packages/mcp/mcp-client/src/tools.ts:McpSessionRefused+0` — 「本次未执行」的拒绝类型。
- `packages/mcp/mcp-client/src/tools.ts:McpToolRegistrationError+0` — 回滚后的失败信号。
- `packages/mcp/mcp-client/src/tool-loading.ts:McpToolLoader+0` — 按需加载器、目录、每 Agent 的已加载集合。
- `packages/mcp/mcp-client/src/server-context.ts:registerServerContext+0` — 资源与 instructions 的两处注入。

**管理器**

- `packages/mcp/mcp-manager/src/index.ts:McpServerManager+0` — 双来源、串行 tail、状态注册表。
- `packages/mcp/mcp-manager/src/index.ts:reconcileOnce+0` — 三段对账。
- `packages/mcp/mcp-manager/src/index.ts:register+0` — 插件贡献条目与幂等 disposer。
- `packages/mcp/mcp-manager/src/index.ts:list+0` — 配置项在前、注册项在后、保留记录最后。
- `packages/mcp/mcp-manager/src/index.ts:whenSettled+0` — 「首轮尝试」的等待语义。
- `packages/mcp/mcp-manager/src/index.ts:restart+0` — 单条目重建。
- `packages/mcp/mcp-manager/src/index.ts:probe+0` — 探测并保留清理失败。
- `packages/mcp/mcp-manager/src/index.ts:validateEntries+0` — 凭证键唯一、传输字段互斥。
- `packages/mcp/mcp-manager/src/index.ts:clientConfig+0` — 条目到客户端配置的投影（`failOnStartupError: false`、`expandTemplates: true`）。
- `packages/mcp/mcp-manager/src/index.ts:retainCleanupFailure+0` — 第一份诊断 + 逻辑与的 `closeConfirmed`。
- `packages/mcp/mcp-manager/src/entry.ts:McpManagedServerEntry+0` — 扁平条目与「为何不用每传输联合」的理由。
- `packages/mcp/mcp-manager/src/entry.ts:ServerEntrySchema+0` — 默认值：`startupTimeoutMs` 30000、`toolLoading` eager。
- `packages/mcp/mcp-manager/src/server-row.ts:Config+0` — 单服务器行，`enabled` 用 `z.never()` 拒绝。

**资源与账号**

- `packages/mcp/mcp-resources/src/index.ts:McpResourceRuntime+0` — 作用域层、系统提示段、工具生命周期。
- `packages/mcp/mcp-resources/src/index.ts:register+0` — 首个提供者注册工具、末个提供者撤下工具。
- `packages/mcp/mcp-resources/src/index.ts:McpResourceRuntime.request+0` — 先解析作用域再发起网络操作。
- `packages/mcp/mcp-resources/src/tools.ts:registerResourceTools+0` — 三个只读且并发安全的工具。

**连接器**

- `packages/connector/cli-account/src/index.ts:CliAccounts+0` — 宿主服务、`commandTimeoutMs` 默认 30000、注册文档（prepare 与运行时上下文的关系）。
- `packages/connector/cli-account/src/runtime.ts:CliAccountRuntime+0` — 一次一个操作、观察者只读、失败只留最后一条命令。
- `packages/connector/cli-account/src/runtime.ts:Operation+0` — 操作 id、可取消性、视图。
- `packages/connector/cli-account/src/executor.ts:CliCommandExecutor+0` — CLI 命令执行与超时。
- `packages/connector/upstream-skills/src/index.ts:UpstreamSkills+0` — 上游技能包下载、校验、发布与入口技能列出。
- `packages/connector/feishu/src/index.ts:apply+0` — 账号 + 技能 + 缺件时主动下载。
- `packages/connector/feishu/src/index.ts:Config+0` — `binDir` 覆盖。
- `packages/connector/wecom/src/index.ts:apply+0` — 技能包与 CLI 账号的组合注册。
- `packages/connector/dingtalk/src/index.ts:apply+0` — 同一骨架的另一厂商实例。

复跑命令：

```bash
cd /Users/vincent/workspace/16_AI/deepseek-harness/docs/sourceReader/.progress
python3 ts_anchor.py 'packages/mcp/mcp-client/src/tools.ts:publicToolName+0' 'packages/mcp/mcp-manager/src/index.ts:reconcileOnce+0'
```

### 3.2 已知缺口与未覆盖

- **OAuth 全流程未逐行读**：本篇确认了 `McpOAuthAuthorization` 是显式授权拥有者、`McpOAuthCredentials` 提供被动凭证与刷新、授权失败会进 `waiting-authorization`；但授权尝试的状态机、浏览器回调与 grant 落盘的细节标 `[源码未确认]`。
- **模板展开与脱敏未展开**：确认了 `${credential:…}` 由 `templates.ts`/`credentials.ts` 处理、`binding.redacting` 决定诊断与工具失败文本是否脱敏；具体 token 语法与 `MissingTemplateValue` 的触发面标 `[源码未确认]`。
- **`mcp-account` 的页面呈现未逐行读**：确认它把 `mcp:<server>` 注册进 `connectorAccounts` 并映射 connect / sign-out / retry 三个操作；`present` 的文案细节标 `[源码未确认]`。
- **`upstream-skills` 的下载与校验未逐行读**：确认它按固定提交从归档前缀下载、校验后发布到缓存、并在一个 profile 里让每个插件独占目录；具体校验算法标 `[源码未确认]`。
- **Tencent Docs / Tencent Meeting / Linear 只确认了骨架**：与 Feishu/WeCom 同构（`account.ts` + `presentation.ts` + `locales.ts`），差异细节未展开 `[源码未确认]`。
- **未跑构建与测试**：所有结论来自磁盘上的当前源码，没有执行 `pnpm run test` `[待运行验证]`。
