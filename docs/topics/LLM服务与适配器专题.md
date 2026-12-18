[TOC]

# LLM 服务与适配器专题：一次模型调用从路由到流式回传

> 代码基准：当前分支工作区磁盘状态（工作区干净）；核实日期：2026-12-16；范围：`packages/llm/*`（`llm` 服务接口 + `llm-deepseek`/`llm-mock`/`llm-pi-ai` 等适配器）。本文是 02 篇「一次真实对话」里 `prepareCall`/`stream` 环节的**深化**：讲清路由、适配器注册、prepareCall 冻结、流式协议与错误归一。

## 0. 结论速览

### 0.1 这项能力现在能做什么、谁能用、完成后看到什么

LLM 服务（`LlmRuntime`，`packages/llm/llm/src/index.ts:LlmRuntime+0`）把「一次模型请求」抽象成 **provider 路由 → 适配器注册 → prepareCall 冻结 → stream 流式回传** 四步。谁能用：agent-loop 主循环（经 `prepareCall`/`stream` 组装请求）、任何直接调 `ctx.llm.stream()` 的插件。完成后调用方拿到的是 `AsyncIterable<StreamChunk>`——token 级增量块（`block-start`/`text-delta`/`reasoning-delta`/`tool-call-delta`/`block-end`/`usage`/`finish`），终端 `finish` 带 `reason`（`stop`/`error`/`aborted`）。

### 0.2 关键结论、适用范围与不做什么

- **`LlmAdapter` 是 provider-wire 边界**：一个适配器负责一个或多个 provider 路由的 HTTP 细节；实现类必须加 `attributionHeaders()` 到每个请求（`packages/llm/llm/src/index.ts:LlmAdapter+0` 契约注释）。
- **`prepareCall` 冻结配置与注册**：`PreparedLlmCall.stream()` 只能调用一次，复用或 `callConfigEquals` 不匹配 → `INVALID_PREPARED_CALL`（`packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+41`/`packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+43`）。
- **适配器选择是运行时动态派发**：`stream` 有 129 个实现类型（测试 fixture、Bundle 模型、各 provider 适配器……），静态调用链在 `LlmRuntime.stream` 处结束。
- **错误归一**：`adapterStream` 把适配器选择/派发/迭代失败统一翻成**终端 `error`/`aborted` finish 块**（`adapterFailureChunk`，`packages/llm/llm/src/index.ts:adapterFailureChunk+0`）；middleware/下游 consumer 失败仍保持 throw。
- **不做的事**：`LlmRuntime` 不做 prompt 组装（agent-loop）、不做工具执行（工具系统）、不做 token 计量（token-meter 包）。

## 1. 生产视角

### 1.1 参与者、真实入口与前置条件

| 参与者 | 角色 |
|---|---|
| `LlmRuntime`（`packages/llm/llm/src/index.ts:LlmRuntime+0`） | 服务：`registerAdapter`/`prepareCall`/`stream`/`listModels`/`discoverModels` |
| `LlmAdapter`（`packages/llm/llm/src/index.ts:LlmAdapter+0`，abstract） | 适配器基类：`providerInfo`/`providerRetryPolicy`/`resolveModel`/`prepareCall`/`stream` |
| `PreparedLlmCall`（`packages/llm/llm/src/index.ts:PreparedLlmCall+0`） | 冻结的调用：`config`/`retryPolicy`/`adapterDefaults`/`stream()` |
| `PreparedAdapterCall`（`packages/llm/llm/src/index.ts:PreparedAdapterCall+0`） | 适配器私有的一代模型解析：`model`/`stream()` |
| `DeepSeekAdapter`（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter+0`） | 真实适配器示例（直连 fetch + SSE 翻译） |
| `MockAdapter`（`packages/experimental/llm-mock/src/index.ts:MockAdapter+0`） | 测试/演示适配器（返回固定 reply） |
| `PiAiAdapter`（`packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter+0`） | 库后端适配器（snapshot 配置） |

前置条件：

1. `LlmRuntime` 已注入上下文（`ctx.llm`）；
2. 至少一个 provider 路由已 `registerAdapter(providers, adapter)`；
3. `GenerateOptions` 已带 `provider`/`model`/`messages`；若走 `prepareCall`，还需 `LlmCallConfig`。

### 1.2 生产主流程图与环节小结

```mermaid
flowchart TD
    A["LlmRuntime.prepareCall(config, signal, configure)"] --> R["registration(provider)<br/>查适配器注册表"]
    R -->|无注册| E1["LlmError NO_ADAPTER"]
    R --> AC["adapter.prepareCall(provider, model, signal)<br/>适配器私有：连接+模型解析"]
    AC --> NM["normalizeModelInfo<br/>适配器模型元数据归一"]
    NM --> CFG["resolveCallWithInfo<br/>reasoningEffort 校验 + maxTokens 默认"]
    CFG --> FR["deepFreeze 冻结 config/context"]
    FR --> OUT["Object.freeze({config, retryPolicy, adapterDefaults, ...})<br/>返回 PreparedLlmCall"]
    OUT --> S["PreparedLlmCall.stream(options)<br/>校验 config + dispatched 一次性"]
    S --> SW["streamWithRegistration → llm/stream 水瀑"]
    SW --> AS["adapterStream<br/>forAdapter 投影 + 派发适配器"]
    AS --> CH["yield StreamChunk*<br/>block-start/text-delta/.../block-end/usage/finish"]
```

环节小结（自上而下）：

1. **路由**：`registration(provider)`（`packages/llm/llm/src/index.ts:LlmRuntime.registration+0`）查 `adapters: Map<provider, AdapterRegistration>`，无注册抛 `NO_ADAPTER`。
2. **适配器解析**：`adapter.prepareCall` 返回 `PreparedAdapterCall`（一代模型解析 + 绑定 stream）。
3. **归一**：`normalizeModelInfo` 把适配器返回的 `LlmResolvedModelInfo` 归一（上下文容量、默认 maxTokens、reasoning、systemPromptUpdate、toolUpdate）。
4. **配置解析**：`resolveCallWithInfo`（`packages/llm/llm/src/index.ts:LlmRuntime.resolveCallWithInfo+0`）处理 `reasoningEffort` 校验（`UNSUPPORTED_REASONING_EFFORT`）与 `maxTokens` 默认物化。
5. **冻结**：`deepFreeze(structuredClone(...))` 复制后深冻结；`adapterDefaults` 记录哪些字段是适配器物化而非调用方提案。
6. **派发**：`PreparedLlmCall.stream()` 一次性（`dispatched` 标志），`callConfigEquals` 不匹配抛 `INVALID_PREPARED_CALL`。
7. **流式**：`streamWithRegistration` 包 `llm/stream` 水瀑（middleware 可监听/包装）→ `adapterStream`。

### 1.3 输入、处理环节、输出与接收方

| 环节 | 输入 | 输出 | 接收方 |
|---|---|---|---|
| `registerAdapter` | `providers: string[]` + `LlmAdapter` | `AdapterRegistrationHandle` | 注册者 |
| `prepareCall` | `LlmCallConfig`（provider/model/reasoningEffort/temperature/maxTokens/stop）+ `signal?` + `configure?` | `PreparedLlmCall` | 调用方（agent-loop） |
| `stream` | `GenerateOptions` | `AsyncIterable<StreamChunk>` | 调用方（agent-loop/插件） |
| `listModels`/`discoverModels` | provider | `LlmModelInfo[]` | GUI/模型目录 |

`StreamChunk`（`packages/llm/llm/src/types.ts:StreamChunk+0`）联合：`block-start`/`text-delta`/`reasoning-delta`/`tool-call-delta`（id/name/argumentsDelta）/`block-end`（完整 ContentBlock）/`usage`（TokenUsage）/`finish`（reason + 可选 replayState）。`finish` 的 `reason` 三态：`{kind:'stop'}`、`{kind:'error', failure}`、`{kind:'aborted', failure}`。

### 1.4 业务分支、异常表现、重复操作与边界

| 分支/异常 | code | 触发 |
|---|---|---|
| 无适配器 | `NO_ADAPTER` | `registration()` 查不到 provider |
| 重复注册 | `DUPLICATE_ADAPTER` | 同 provider 二次 `registerAdapter` |
| 复用已派发调用 | `INVALID_PREPARED_CALL` | `PreparedLlmCall.stream()` 第二次调用 |
| 配置变更后派发 | `INVALID_PREPARED_CALL` | `callConfigEquals(options, resolvedConfig)` 为 false |
| 不支持的 reasoning | `UNSUPPORTED_REASONING_EFFORT` | 模型未声明/未列该档位 |
| 缺凭证 | `MISSING_CREDENTIAL` | 路由无凭证（`llm-deepseek` 的 `missingCredential`） |
| 流空闲超时 | `TIMEOUT`（MESSAGES_IDLE） | 适配器 watchdog 超时（`llm-deepseek` `generate`） |
| 传输失败 | `TRANSPORT` | fetch/连接层错误（`llm-deepseek` `generate`） |
| 空响应 | `EMPTY_RESPONSE` | 正常完成但零内容块（`packages/llm/llm/src/error.ts:EMPTY_RESPONSE_CODE+0`） |
| 上下文超限 | `CONTEXT_WINDOW_EXCEEDED` | `isContextWindowExceededError` 分类（`packages/llm/llm/src/error.ts:isContextWindowExceededError+0`） |
| 配额耗尽 | `QUOTA`/`ACCOUNT_QUOTA` | `isQuotaExceededError` 分类（`packages/llm/llm/src/error.ts:isQuotaExceededError+0`） |

重复操作：同一 `LlmRuntime` 可并发多个 `stream`；`prepareCall` 每请求一次，`stream` 恰好一次。边界：`maxTokens` 默认来自适配器 `LlmResolvedModelInfo.defaultMaxTokens`；`stop` 列表逐元素比较（`callConfigEquals`，`packages/llm/llm/src/call-config.ts:callConfigEquals+0`）。

### 1.5 一次真实操作示例

以 DeepSeek 直连适配器为例（`llm-deepseek`）：

1. agent-loop 调 `LlmRuntime.prepareCall({provider:'deepseek', model:'deepseek-chat', ...})`；
2. `registration('deepseek')` 命中 `DeepSeekAdapter` 的注册；`adapter.prepareCall` 连接 + `modelInfo(connection, provider, model)`（`packages/llm/llm-deepseek/src/model-info.ts:modelInfo+0`）；
3. `resolveCallWithInfo` 校验 reasoning/maxTokens；`deepFreeze` 冻结；
4. 调用方 `PreparedLlmCall.stream({messages, tools, ...})`——config 一致、首次派发；
5. `adapterStream` → `DeepSeekAdapter.request`（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+0`）：`prepareImages` 归一图片 → `prepareFileIds` 上传文件 → `serialize` 组装 body → `fetch` POST `/messages`（`anthropic-version: 2023-06-01`，SSE）→ `parseSse` 翻译成 `StreamChunk`；
6. 终端 `finish {kind:'stop'}`（或 `error`/`aborted`）。

## 2. 开发视角

### 2.1 实现地图：入口、注册点、核心源码与测试

| 文件 | 关键符号 | 职责 |
|---|---|---|
| `packages/llm/llm/src/index.ts` | `packages/llm/llm/src/index.ts:LlmRuntime+0`、`packages/llm/llm/src/index.ts:LlmAdapter+0`、`packages/llm/llm/src/index.ts:PreparedLlmCall+0`、`packages/llm/llm/src/index.ts:PreparedAdapterCall+0`、`packages/llm/llm/src/index.ts:LlmError+0`、`packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+0`、`packages/llm/llm/src/index.ts:LlmRuntime.registration+0`、`packages/llm/llm/src/index.ts:LlmRuntime.resolveCallWithInfo+0`、`packages/llm/llm/src/index.ts:LlmRuntime.normalizeModelInfo+0`、`packages/llm/llm/src/index.ts:LlmRuntime.adapterStream+0`、`packages/llm/llm/src/index.ts:LlmRuntime.streamWithRegistration+0`、`packages/llm/llm/src/index.ts:adapterFailureChunk+0`、`packages/llm/llm/src/index.ts:LlmRuntime.forAdapter+0`、`packages/llm/llm/src/index.ts:LlmRuntime.fileReadPath+0` | 服务主体 + 错误归一 + 文件/图片投影 |
| `packages/llm/llm/src/call-config.ts` | `packages/llm/llm/src/call-config.ts:LlmCallConfig+0`、`packages/llm/llm/src/call-config.ts:ConfigureCall+0`、`packages/llm/llm/src/call-config.ts:callConfigEquals+0`、`packages/llm/llm/src/call-config.ts:LlmCallConfigAdapterDefaults+0` | 调用配置与相等比较 |
| `packages/llm/llm/src/error.ts` | `packages/llm/llm/src/error.ts:LLM_FAILURE_CODES+0`、`packages/llm/llm/src/error.ts:BuiltinLlmFailureCode+0`、`packages/llm/llm/src/error.ts:isContextWindowExceededError+0`、`packages/llm/llm/src/error.ts:isQuotaExceededError+0`、`packages/llm/llm/src/error.ts:CONTEXT_WINDOW_EXCEEDED_CODE+0`、`packages/llm/llm/src/error.ts:QUOTA_EXCEEDED_CODE+0`、`packages/llm/llm/src/error.ts:EMPTY_RESPONSE_CODE+0`、`packages/llm/llm/src/error.ts:INVALID_CREDENTIAL_CODE+0` | 错误码表 + 分类器 |
| `packages/llm/llm/src/types.ts` | `packages/llm/llm/src/types.ts:StreamChunk+0`、`packages/llm/llm/src/types.ts:GenerateOptions+0`、`packages/llm/llm/src/types.ts:LlmResolvedModelInfo+0`、`packages/llm/llm/src/types.ts:ToolSchema+0`、`packages/llm/llm/src/types.ts:ToolHistory+0`、`packages/llm/llm/src/types.ts:RequestMessage+0` | 全部类型词汇 |
| `packages/llm/llm-deepseek/src/adapter.ts` | `packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter+0`、`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.prepareCall+0`、`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.stream+0`、`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+0`、`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+0` | 直连 fetch 适配器 |
| `packages/llm/llm-deepseek/src/model-info.ts` | `packages/llm/llm-deepseek/src/model-info.ts:modelInfo+0` | 模型元数据解析 |
| `packages/llm/llm-deepseek/src/host.ts` | `packages/llm/llm-deepseek/src/host.ts:registerDeepSeekProvider+0` | provider 注册入口 |
| `packages/experimental/llm-mock/src/index.ts` | `packages/experimental/llm-mock/src/index.ts:MockAdapter+0`、`packages/experimental/llm-mock/src/index.ts:apply+0`、`packages/experimental/llm-mock/src/index.ts:MOCK_MODEL+0` | 固定回复适配器 |
| `packages/llm/llm-pi-ai/src/adapter.ts` | `packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter+0`、`packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter.prepareCall+0`、`packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter.streamWithSnapshot+0` | 库后端适配器 |

测试锚点：`packages/llm/llm-deepseek/tests/adapter.spec.ts`、`packages/llm/llm-deepseek/tests/prepared-call.spec.ts`、`packages/llm/llm-pi-ai/tests/adapter.spec.ts`、`packages/llm/llm/tests/`（如有）。

### 2.2 技术前置条件：配置、依赖、初始化、顺序与权限

- **注册**：`ctx.llm.registerAdapter(providers, adapter)`（`packages/llm/llm/src/index.ts:LlmRuntime.registerAdapter+0`）——返回 `AdapterRegistrationHandle`，dispose 后路由失效（再派发抛 `REGISTRATION_DISPOSED`）。`packages/llm/llm/src/index.ts:LlmRuntime.prepareRoutes+0` 构建注册表；`packages/llm/llm/src/index.ts:LlmRuntime.commitRoutes+0` 原子提交；重复 provider 抛 `DUPLICATE_ADAPTER`。
- **配置**：`LlmCallConfig` = `{provider, model, reasoningEffort?, temperature?, maxTokens?, stop?}`；适配器自身配置在 `adapter` 构造时注入（如 `DeepSeekAdapter` 的 `dependencies`）。
- **初始化顺序**：先 `LlmRuntime`，再 `registerAdapter`，再使用。`registerDeepSeekProvider`（`packages/llm/llm-deepseek/src/host.ts:registerDeepSeekProvider+0`）是 host 侧装配入口。
- **凭证**：由适配器依赖的 `resolveAuth` 解析（`llm-deepseek`）；缺凭证抛 `MISSING_CREDENTIAL`，凭证作废时 `auth.revoked` 中止流（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+10`）。

### 2.3 真实调用链与关键源码锚点

**链 A：prepareCall → stream**

```
LlmRuntime.prepareCall(config)                                       packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+0
  → registration(provider)                                           packages/llm/llm/src/index.ts:LlmRuntime.registration+0
  → adapter.prepareCall(provider, model, signal)        适配器实现
  → normalizeModelInfo(registration, model, ...)                     packages/llm/llm/src/index.ts:LlmRuntime.normalizeModelInfo+0
  → resolveCallWithInfo(proposed, modelInfo)                         packages/llm/llm/src/index.ts:LlmRuntime.resolveCallWithInfo+0
  → deepFreeze(structuredClone(...))                    冻结
  → Object.freeze({config, retryPolicy, adapterDefaults, stream})    packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+29
  → PreparedLlmCall.stream(options)                                  packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+39
      → streamWithRegistration → ctx.waterfall('llm/stream')         packages/llm/llm/src/index.ts:LlmRuntime.streamWithRegistration+0
      → adapterStream(options, prepared)                             packages/llm/llm/src/index.ts:LlmRuntime.adapterStream+0
          → dispatch(this.forAdapter(projectedOptions, adapter))  投影+派发
          → yield StreamChunk*
```

**链 B：DeepSeek 适配器流式**

```
DeepSeekAdapter.generate(options, connection)                           packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+0
  → watchdog(idleWatchdog, MESSAGES_IDLE)               空闲看门狗
  → this.request(options, connection, ...)                              packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+0
      → prepareImages → prepareFileIds → serialize → fetch POST /messages
      → parseSse(response.body, activity)                SSE→StreamChunk
  → 失败分类：TIMEOUT/ABORTED/TRANSPORT/LlmError 透传                          packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+12
```

关键差异：`prepareCall` 的 `adapterCall.stream(options)` 与 `adapter.stream(options)` 是两个入口——前者绑定一代解析（复用，不重读动态连接事实），后者每次重读。`forAdapter`（`packages/llm/llm/src/index.ts:LlmRuntime.forAdapter+0`）在 replay 状态属于**另一适配器**时剥离 `replayState`（改为 `{kind:'model', provider, model}`）。

### 2.4 字段、转换、状态、持久化与响应

**`PreparedLlmCall` 字段**：`config`（detached deep-frozen）、`retryPolicy`（不可变）、`context?`、`inputModalities?`、`systemPromptUpdate?`、`toolUpdate?`、`adapterDefaults`（`{reasoningEffort?, maxTokens?}`）、`stream()`。

**`LlmResolvedModelInfo` 字段**（`packages/llm/llm/src/types.ts:LlmResolvedModelInfo+0`）：基础 `LlmModelInfo` + `context?`/`defaultMaxTokens?`/`reasoning?`/`systemPromptUpdate?`/`toolUpdate?`。

**投影**：`adapterStream` 里 `projectFilesToText`（文件→handle 文本）、`projectImagesForTextModel`（非图像模型→占位）、`projectToolUpdates`（`toolUpdate: 'in-history' | 'addition-only'` 决定工具声明投影，`packages/llm/llm/src/types.ts:ToolUpdate+0`）。工具变化在**每条路由都记日志**，但只有声明模式决定它实际收到什么（`packages/llm/llm/src/index.ts:LlmRuntime.adapterStream+42`）。

**持久化**：replay 状态在 `message.source.replayState`（`ReplayEnvelope`）；`adapterFailureChunk` 把失败翻成终端块而非抛。`GenerateOptions.sessionId` 由 loop 打标，replay 用它分离游标。

### 2.5 核心机制、分支、失败处理与必须保持的规则

1. **一次性派发**：`dispatched` 布尔在 `PreparedLlmCall.stream()` 首次调用置 true；二次调用抛 `INVALID_PREPARED_CALL`（`packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+40`）。
2. **配置一致性**：`callConfigEquals` 比较 provider/model/reasoningEffort/temperature/maxTokens/stop（元素级）；派发时配置变 → `INVALID_PREPARED_CALL`（`packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+43`）。
3. **错误归一**：`adapterStream` 用 try/catch 把「适配器选择/派发/迭代」三类失败 yield 成终端 `finish {kind:'error'|'aborted'}`（`adapterFailureChunk`，`packages/llm/llm/src/index.ts:adapterFailureChunk+0`）；`isAborted` 或 signal.aborted → aborted，否则 error。middleware/consumer 失败保持 throw（`packages/llm/llm/src/index.ts:LlmRuntime.adapterStream+79` 注释：结束 adapter-owned try 再 yield）。
4. **取消传播**：`DeepSeekAdapter.generate` 用 `AbortSignal.any([consumer.signal, options.signal])`（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+2`），`consumer.abort()` 在 finally 拥有 socket teardown；被遗弃的请求 drain 不会重新挂起（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+22` 注释）。
5. **凭证生命周期**：请求以凭证结束（`auth.revoked` 合并进 signal，`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+10`）——凭证撤回即中止上游响应，如同调用方取消。
6. **文件/图片投影**：文件永不 native 派发（只发 handle 文本，`packages/llm/llm/src/index.ts:LlmRuntime.adapterStream+33`）；非图像模型收到 `projectImagesForTextModel` 的占位。
7. **replay 跨适配器剥离**：`forAdapter`（`packages/llm/llm/src/index.ts:LlmRuntime.forAdapter+0`）——历史 route 的 provider 属于另一适配器时剥 `replayState`，避免用错误适配器回放。
8. **空闲看门狗**：`idleWatchdog(signal, streamIdleTimeoutMs, 'MESSAGES_IDLE')`——流空闲超时抛 `TIMEOUT`（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+3`/`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+12`）。
9. **重试策略**：`providerRetryPolicy` 由适配器声明（`packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.providerRetryPolicy+0`），`LlmRuntime.retryPolicy(provider)` 取回；`RETRY_CODE_CHOICES`（`packages/llm/llm/src/error.ts:RETRY_CODE_CHOICES+0`）列出可作重试选择的码（`EMPTY_RESPONSE`/`MALFORMED_RESPONSE`/`QUOTA`/`RATE_LIMIT`/`SERVER`/`STREAM_CLOSED`/`TIMEOUT`/`TRANSPORT`/`INVALID_TOOL_ARGUMENTS`）。
10. **HTTP 码**：`BuiltinLlmFailureCode` = 码表键 ∪ `` `HTTP_${number}` ``——未分类的 HTTP 状态码保留原始数字。

### 2.6 开发图、配置表与异常对照表

**错误码分类表**（`LLM_FAILURE_CODES`，`packages/llm/llm/src/error.ts:LLM_FAILURE_CODES+0`，部分）：

| 类别 | 码 | retryChoice |
|---|---|---|
| 取消 | `ABORTED` | — |
| 认证 | `AUTH`/`INVALID_CREDENTIAL`/`MISSING_CREDENTIAL` | — |
| 配额 | `QUOTA`/`ACCOUNT_QUOTA` | QUOTA ✓ |
| 限流 | `RATE_LIMIT` | ✓ |
| 服务端 | `SERVER`/`TRANSPORT`/`TIMEOUT`/`STREAM_CLOSED`/`EMPTY_RESPONSE` | ✓ |
| 模型 | `CONTEXT_WINDOW_EXCEEDED`/`MODEL_UNSUPPORTED`/`UNSUPPORTED_REASONING_EFFORT`/`UNKNOWN_MODEL` | — |
| 协议 | `MALFORMED_RESPONSE`/`INVALID_TOOL_ARGUMENTS`/`INVALID_RESPONSE` | ✓（前两者） |
| 运行时 | `NO_ADAPTER`/`DUPLICATE_ADAPTER`/`INVALID_PREPARED_CALL`/`REGISTRATION_DISPOSED` | — |
| 图片 | `IMAGE_OFFLOAD_REQUIRED`（带 `offloadImages`） | — |

### 2.7 验证方式与可观察结果

- **单测**：`pnpm run test -t "prepared call"`、`-t "adapter"`（llm-deepseek/llm-pi-ai）。
- **回放**：`pnpm run test:snapshot -t <name>` 重放录制会话——检查 `finish` 块的 `reason` 与 `replayState` 是否一致。
- **可观察**：`llm/stream` 水瀑（middleware 可监听每个请求）；`request/header` 事件（loop 侧）记录 provider/model/context；`stream` 返回的 chunk 序列是唯一可信输出。
- **锚点校验**：`python3 docs/sourceReader/.progress/ts_anchor.py 'packages/llm/llm/src/index.ts:LlmRuntime+0' ...`。

### 2.8 后续引用与修改联动清单

改 LLM 服务前必读：`packages/llm/llm/README.md`、`packages/llm/llm-deepseek/README.md`、`docs/user/guide/providers.md`（provider 配置指南）。改 `LlmAdapter` 契约需同步：所有适配器实现（DeepSeek/PiAi/Mock + 129 个测试/演示类型）、`agent-loop` 的 `prepareCall` 调用点、`llm/stream` 水瀑的监听者。**新增 provider**：实现 `LlmAdapter` 子类 → `registerAdapter` → 若 GUI 需模型目录则 override `listModels`。

## 3. 证据、缺口与源码索引

### 3.1 锚点总表

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---------|---------|-------|------|
| 1 | packages/llm/llm/src/index.ts:LlmRuntime+0 | packages/llm/llm/src/index.ts | 337–1231 | LLM 核心服务类 |
| 2 | packages/llm/llm/src/index.ts:LlmAdapter+0 | packages/llm/llm/src/index.ts | 184–251 | 适配器接口 |
| 3 | packages/llm/llm/src/index.ts:LlmRuntime.registerAdapter+0 | packages/llm/llm/src/index.ts | 381–394 | 注册适配器 |
| 4 | packages/llm/llm/src/index.ts:LlmRuntime.commitRoutes+0 | packages/llm/llm/src/index.ts | 450–461 | 原子路由提交 |
| 5 | packages/llm/llm/src/index.ts:LlmRuntime.retryPolicy+0 | packages/llm/llm/src/index.ts | 432–434 | 重试策略 |
| 6 | packages/llm/llm/src/index.ts:LlmRuntime.prepareCall+0 | packages/llm/llm/src/index.ts | 955–985 | 冻结调用准备 |
| 7 | packages/llm/llm/src/index.ts:LlmRuntime.resolveCallWithInfo+0 | packages/llm/llm/src/index.ts | 907–929 | 解析模型信息 |
| 8 | packages/llm/llm/src/index.ts:LlmRuntime.normalizeModelInfo+0 | packages/llm/llm/src/index.ts | 862–882 | 标准化模型元数据 |
| 9 | packages/llm/llm/src/index.ts:LlmRuntime.adapterFailureChunk+0 | packages/llm/llm/src/index.ts | 1183–1186 | 适配器失败块 |
| 10 | packages/llm/llm/src/index.ts:LlmRuntime.forAdapter+0 | packages/llm/llm/src/index.ts | 471–479 | 适配器查询 |
| 11 | packages/llm/llm/src/types.ts:StreamChunk+0 | packages/llm/llm/src/types.ts | 496–546 | 流式块类型 |
| 12 | packages/llm/llm/src/types.ts:ToolUpdate+0 | packages/llm/llm/src/types.ts | 100–128 | 工具更新块 |
| 13 | packages/llm/llm/src/error.ts:LLM_FAILURE_CODES+0 | packages/llm/llm/src/error.ts | 17–31 | 错误码枚举 |
| 14 | packages/llm/llm/src/error.ts:EMPTY_RESPONSE_CODE+0 | packages/llm/llm/src/error.ts | 33–33 | 空响应错误码 |
| 15 | packages/llm/llm/src/error.ts:isContextWindowExceededError+0 | packages/llm/llm/src/error.ts | 104–106 | 上下文溢出判定 |
| 16 | packages/llm/llm/src/error.ts:isQuotaExceededError+0 | packages/llm/llm/src/error.ts | 108–110 | 配额溢出判定 |
| 17 | packages/llm/llm/src/index.ts:isContextWindowExceededError+0 | packages/llm/llm/src/index.ts | 1205–1207 | 上下文溢出（LlmRuntime 侧）|
| 18 | packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter+0 | packages/llm/llm-deepseek/src/adapter.ts | 50–284 | DeepSeek 适配器 |
| 19 | packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.generate+0 | packages/llm/llm-deepseek/src/adapter.ts | 70–137 | DeepSeek 生成流 |
| 20 | packages/llm/llm-deepseek/src/adapter.ts:DeepSeekAdapter.request+0 | packages/llm/llm-deepseek/src/adapter.ts | 96–156 | DeepSeek HTTP 请求 |
| 21 | packages/llm/llm-openai-compatible/src/adapter.ts:OpenAICompatibleAdapter+0 | packages/llm/llm-openai-compatible/src/adapter.ts | 45–339 | OpenAI 兼容适配器 |
| 22 | packages/llm/llm-openai-compatible/src/adapter.ts:OpenAICompatibleAdapter.generate+0 | packages/llm/llm-openai-compatible/src/adapter.ts | 68–177 | OpenAI 兼容生成流 |
| 23 | packages/llm/llm-openai-compatible/src/adapter.ts:OpenAICompatibleAdapter.request+0 | packages/llm/llm-openai-compatible/src/adapter.ts | 92–170 | OpenAI 兼容 HTTP 请求 |
| 24 | packages/llm/llm-anthropic/src/adapter.ts:AnthropicAdapter+0 | packages/llm/llm-anthropic/src/adapter.ts | 48–361 | Anthropic 适配器 |
| 25 | packages/llm/llm-anthropic/src/adapter.ts:AnthropicAdapter.generate+0 | packages/llm/llm-anthropic/src/adapter.ts | 75–181 | Anthropic 生成流 |
| 26 | packages/llm/llm-anthropic/src/adapter.ts:AnthropicAdapter.request+0 | packages/llm/llm-anthropic/src/adapter.ts | 103–180 | Anthropic HTTP 请求 |
| 27 | packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter+0 | packages/llm/llm-pi-ai/src/adapter.ts | 21–258 | PiAI 适配器 |
| 28 | packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter.generate+0 | packages/llm/llm-pi-ai/src/adapter.ts | 36–97 | PiAI 生成流 |
| 29 | packages/llm/llm-pi-ai/src/adapter.ts:PiAiAdapter.request+0 | packages/llm/llm-pi-ai/src/adapter.ts | 62–118 | PiAI 请求方法 |
| 30 | packages/llm/llm-gateway/src/index.ts:parseSse+0 | packages/llm/llm-gateway/src/index.ts | 207–254 | SSE 解析函数 |
| 31 | packages/llm/llm-gateway/src/index.ts:normalizeGatewayModel+0 | packages/llm/llm-gateway/src/index.ts | 77–89 | Gateway 模型标准化 |

### 3.2 缺口

- `registerAdapter`/`commitRoutes` 的原子提交细节本文只给结论，未展开注册事务。
- `discoverModels`/`remoteDiscoverModels`（GUI 模型目录）未展开。
- `llm/stream` 水瀑的具体 listener（replay/retry 策略插件）在其它篇。

## 4. 术语表（大白话解释）

- **provider 路由**：注册表里一个 provider 名（如 `deepseek`）到适配器实例的映射。
- **适配器（adapter）**：负责某 provider 的 HTTP/库调用细节的类；是 harness 消息词汇到 provider wire 词汇的翻译层。
- **prepareCall 冻结**：先解析模型元数据、校验并物化配置、绑定一代解析，然后深冻结；后续 `stream()` 复用这一代。
- **流式块（StreamChunk）**：token 级增量或事件块；`finish` 是终端块。
- **SSE 翻译**：provider 的 `text/event-stream` 响应被 `parseSse` 逐事件翻译成 harness 的 `StreamChunk`。
- **replayState**：成功响应的可重放元数据（`ReplayEnvelope`），供回放/重试时复用。
