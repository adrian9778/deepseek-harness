# Web访问专题 · web seam（WebRuntime 供应商选择）、search/fetch providers、tool-web 工具层

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）

> 范围：讲透 web 族——**seam** `@deepseek-ai/dsh-web`（`packages/web/web`：`WebRuntime` 服务、执行时供应商选择规则、search/fetch 请求与结果词汇、`WebFetchBody` 闭包联合）；**providers** `web-fetch-http`（本机 HTTP(S) 拉取：URL 策略、同源重定向、字节与时间上限、解码）与 `web-deepseek-api`（DeepSeek Search/Fetch API：凭证归组、每秒限流）与 `web-search-deepseek`（DeepSeek Messages 原生 `web_search` 服务器工具）与 `web-deepseek-api` 共用的 `dsh-deepseek-auth`；**模型面** `@deepseek-ai/dsh-tool-web`（`web_search`/`web_fetch`：schema、上限、HTML→Markdown 转换、截断、卡片 meta）。工具注册与提示词见 [`工具系统专题`](./工具系统专题.md)；凭证 seam 见 [`设置凭证与交互专题`](./设置凭证与交互专题.md)。

> 读完能回答：`web_search`/`web_fetch` 什么时候对模型可见、什么时候只是「可见但执行报错」？一次搜索到底走哪个 provider（配置项、模型路由偏好、单可用自动选、歧义/不可用四类错误）？`available()` 与 `ready()` 差在哪、为什么「选择失败」反而回答 true？本机 fetch 为什么拒绝跨源重定向、URL 里带账号密码会怎样、Content-Length 超上限与流式超限的处理为什么不同？DeepSeek 的两套 search（Search API vs Messages 原生工具）各花什么钱、凭证怎么选（auto 跟着对话最近一次模型请求的路由）？`searchRequestsPerSecond` 的等待算不算在调用方超时里？HTML 转 Markdown 深度为什么封顶 512、截断脚注怎么保证「卡片与模型看到的文字一致」？

---

## 0. 结论速览（30 秒版）

- **一个 seam 两个能力**：search 与 fetch 故意共用 `ctx.web`——供应商选择、取消、错误、产品配置只有一个 owner；请求/结果类型各自独立。`WebRuntime extends TypertRemoteService`（`super(ctx,'web')`，Client 侧 Remote 命名空间 `web`，暴露 `listProviders`）。
- **选择发生在执行时，永不完全依赖注册顺序**：配置 id 命中且 available ⇒ 用它；配置了但没注册 ⇒ `WEB_PROVIDER_CONFIGURED_MISSING`；注册了但不可用 ⇒ `WEB_PROVIDER_CONFIGURED_UNAVAILABLE`；未配置时**先按模型路由偏好**（DeepSeek 路由偏好 `deepseek-official`，其他路由/非模型请求偏好 `deepseek-search-api`），再「恰好一个可用 ⇒ 自动选」，多个可用 ⇒ `WEB_PROVIDER_AMBIGUOUS`，零可用 ⇒ `WEB_PROVIDER_UNAVAILABLE`。
- **可见性是门，执行是第二道**：tool-web 只在 `ctx.web.searchReady()/fetchReady()` 为真时把工具呈现给该 Agent；已启用的工具在 provider 不可用时**仍然可见**，执行时抛结构化 `WebError`。`ready()` 只做配置检查、绝不打网络；**选择失败时 ready 回答 true**（让操作自己报出同一个结构化错误）。
- **本机 fetch 是安全边界最密的 provider**：仅 http/https、URL 长度 ≤2048、URL 内嵌账号密码拒绝、只跟随同源重定向（跨源 ⇒ 报「请直接用该 URL 重试」）、重定向跳数封顶、响应字节封顶（Content-Length 已知超限直接拒；流式增长超限则裁断并标 truncated）、只有真正的字节裁断才允许 UTF-8 尾部不完整。
- **DeepSeek 两套 search 的成本不同**：Search API（`deepseek-search-api`）每次一次直连 API 请求、按次计费、自带每秒限流（默认 5）；Messages 原生 `web_search_20250305`（`deepseek-official`）每次一次模型回合、无按次收费但花模型 token（默认模型 `deepseek-v4-flash`、`max_uses` 5）。路由偏好让 DeepSeek 模型对话默认走后者。
- **凭证归组归 `dsh-deepseek-auth`**：`auto` 跟随会话——最近一次模型请求用了挂载的 `deepseek-account` 路由 ⇒ 向该路由 origin 发账号凭证；用了 `deepseek-official` ⇒ 发 API key；其他情形 ⇒ API key，没有 key 才用登录账号。`account`/`api-key` 各只用一种。需要挂载路由而设置解析不出 ⇒ 失败，绝不改端点或换凭证。
- **tool-web 只拥有 schema/上限/提示词/呈现，绝不拥有 provider**。默认上限：results 10、queries 10、summary 800 字符、工具超时 30s、fetch 输出 200,000 字符（刻意高于本机 provider 的 100,000 字符正文上限，留出余量）。

---

## 1. 生产视角：一次 web_search / web_fetch

### 1.1 参与者与真实入口

| 参与者 | 真实入口 | 前置条件 | 结果 |
|---|---|---|---|
| 模型 | `web_search{queries[]}`、`web_fetch{url}` | 工具已注册且该 Agent 的 chat route 上 selected provider `ready()` | search 返回 summary answer + sources；fetch 返回 Markdown/纯文正文 |
| 工具层 | `applyWebSearchTool+0` / `applyWebFetchTool+0`（`packages/web/tool-web/src/search.ts`、`fetch.ts`）→ `ctx.web.search/fetch` | inject `['tools','web','systemPrompt','agents']` | 文本 + 持久化 meta（卡片用） |
| seam | `WebRuntime.search+0` / `fetch+0` → `selectSearchProvider+0` / `selectFetchProvider+0` | 至少一个可用 provider，或配置 pin | provider 结果；`maxResults` 由 seam 兜底截断 |
| providers | `registerSearchProvider+0` / `registerFetchProvider+0` | 插件已挂载 | 注册即贡献；`web/providers-changed` 事件通知 UI 重读 `listProviders` |
| 用户 | Settings 里 `web.searchProvider`/`web.fetchProvider`、provider 选择器 | Volatile 配置 | 下一次搜索/抓取即生效，无需重装服务 |

### 1.2 主流程（mermaid）

```mermaid
flowchart TD
  A[模型调用 web_search / web_fetch] --> B{tool-web 已注册该工具?}
  B -- 未启用 --> Z0[工具不存在]
  B -- 启用但 provider 不可用 --> C[执行时 WebError 结构化失败]
  B -- 启用且 searchReady/fetchReady 通过 --> D[seam: selectSearchProvider / selectFetchProvider]
  D --> E{配置 searchProvider / fetchProvider?}
  E -- 有 --> F{已注册?}
  F -- 否 --> G[WEB_PROVIDER_CONFIGURED_MISSING]
  F -- 是 --> H{available?}
  H -- 否 --> I[WEB_PROVIDER_CONFIGURED_UNAVAILABLE]
  H -- 是 --> P[用该 provider]
  E -- 无 --> J{模型请求在 DeepSeek 路由?}
  J -- 是 --> K[偏好 deepseek-official<br/>Messages 原生 web_search]
  J -- 否 --> L[偏好 deepseek-search-api]
  K --> M{偏好 provider 可用?}
  L --> M
  M -- 是 --> P
  M -- 否 --> N{恰好一个可用?}
  N -- 是 --> P
  N -- 否，多个 --> O[WEB_PROVIDER_AMBIGUOUS]
  N -- 否，零 --> Q[WEB_PROVIDER_UNAVAILABLE]
  P --> R[provider.search / provider.fetch<br/>honoring AbortSignal]
  R --> S[seam 兜底: maxResults 截断 → truncated]
  S --> T[tool-web 渲染: Markdown 转换 / 输出字符封顶 / meta 持久化]
```

---

## 2. 结构视角：文件表

| 文件 | 行数 | 职责 |
|---|---|---|
| `packages/web/web/src/index.ts` | 337 | `WebRuntime` 服务：注册表、执行时选择、`searchReady/fetchReady`、`listProviders`（Remote）、`web/providers-changed` emit |
| `packages/web/web/src/types.ts` | 208 | 词汇：`WebSearchRequest/Result/Source`、`WebFetchRequest/Result`、`WebFetchBody` 闭包联合、`WebSearchProvider/WebFetchProvider`、`WebProviderInfo/List`、`WebError` |
| `packages/web/web-fetch-http/src/policy.ts` | 125 | 网络无关的纯策略：URL 解析与限制、同源判定、Content-Type 分类、charset 解析与 decoder 选择 |
| `packages/web/web-fetch-http/src/provider.ts` | 261 | `HttpFetchProvider`：重定向循环、单次请求、读取与字节封顶、解码 |
| `packages/web/web-fetch-http/src/transport-failure.ts` | — | 传输失败归类（`classifyTransportFailure`） |
| `packages/web/web-deepseek-api/src/index.ts` | 340 | 注册 `deepseek-search-api` / `deepseek-fetch-api` 两 provider；配置；凭证归组解析（`resolveTarget+0` 等） |
| `packages/web/web-deepseek-api/src/search.ts` | 167 | `DeepSeekSearchApiProvider`：响应映射、每秒窗口限流、abortable delay |
| `packages/web/web-deepseek-api/src/fetch.ts` | — | `DeepSeekFetchApiProvider` |
| `packages/web/web-deepseek-api/src/transport.ts` | 372 | 共用 POST 传输、错误分类（`searchEndpointError`、`searchAborted`）、abortable 凭证解析 |
| `packages/web/web-search-deepseek/src/index.ts` | 201 | 注册 `deepseek-official`：Anthropic 兼容 Messages 配置 |
| `packages/web/web-search-deepseek/src/provider.ts` | 488 | `DeepSeekSearchProvider`：`web_search_20250305` 请求、`web_search_tool_result` 块解析、模型可见的诊断文案 |
| `packages/web/tool-web/src/index.ts` | ~120 | 插件装配：Config、两个工具的 apply、默认常量 |
| `packages/web/tool-web/src/search.ts` | 426 | `web_search` schema、上限常量、输出格式、卡片 meta |
| `packages/web/tool-web/src/fetch.ts` | 525 | `web_fetch` schema、HTML→Markdown 渲染、深度封顶、输出封顶、卡片 meta |

---

## 3. seam 契约（packages/web/web）

### 3.1 锚点总表

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `packages/web/web/src/index.ts:WebRuntimeConfig+0` | packages/web/web/src/index.ts | 77–85 | seam 配置：searchProvider / fetchProvider 两个 Volatile 字段 |
| 2 | `packages/web/web/src/index.ts:searchReady+0` | packages/web/web/src/index.ts | 220–220 | search 可见性谓词；选择失败时返回 true |
| 3 | `packages/web/web/src/index.ts:selectSearchProvider+0` | packages/web/web/src/index.ts | 229–229 | 执行时 search 供应商选择（配置 pin → 路由偏好 → 单可用自动选） |
| 4 | `packages/web/web/src/index.ts:fetchReady+0` | packages/web/web/src/index.ts | 261–261 | fetch 可见性谓词 |
| 5 | `packages/web/web/src/index.ts:selectFetchProvider+0` | packages/web/web/src/index.ts | 266–266 | 执行时 fetch 供应商选择（无路由偏好，只有 configured） |
| 6 | `packages/web/web/src/types.ts:WebSearchProvider+0` | packages/web/web/src/types.ts | 126–148 | search provider 接口：id / available() / ready?() / search() |
| 7 | `packages/web/web/src/types.ts:WebFetchProvider+0` | packages/web/web/src/types.ts | 154–176 | fetch provider 接口 |
| 8 | `packages/web/web-fetch-http/src/policy.ts:parseFetchUrl+0` | packages/web/web-fetch-http/src/policy.ts | 26–26 | 拒非 http(s) 与 URL 内嵌账号密码 |
| 9 | `packages/web/web-fetch-http/src/policy.ts:validateFetchUrl+0` | packages/web/web-fetch-http/src/policy.ts | 50–50 | 长度 ≤2048 + parseFetchUrl |
| 10 | `packages/web/web-fetch-http/src/policy.ts:isSameOrigin+0` | packages/web/web-fetch-http/src/policy.ts | 65–65 | scheme + hostname + port 相同 |
| 11 | `packages/web/web-fetch-http/src/policy.ts:classifyContentType+0` | packages/web/web-fetch-http/src/policy.ts | 78–78 | → 'html' / 'text' / undefined |
| 12 | `packages/web/web-fetch-http/src/policy.ts:parseCharset+0` | packages/web/web-fetch-http/src/policy.ts | 92–92 | 从 Content-Type 抽 charset |
| 13 | `packages/web/web-fetch-http/src/policy.ts:decoderForCharset+0` | packages/web/web-fetch-http/src/policy.ts | 107–107 | 按 charset 选 TextDecoder |
| 14 | `packages/web/web-fetch-http/src/provider.ts:HttpFetchProvider+0` | packages/web/web-fetch-http/src/provider.ts | 34–228 | 本机 HTTP(S) provider（id `http`） |
| 15 | `packages/web/web-fetch-http/src/provider.ts:followAndRead+0` | packages/web/web-fetch-http/src/provider.ts | 66–66 | `redirect: 'manual'` 自己跟、每跳重新 validateFetchUrl |
| 16 | `packages/web/web-fetch-http/src/provider.ts:requestOnce+0` | packages/web/web-fetch-http/src/provider.ts | 113–113 | 单次 GET + 头部 + signal |
| 17 | `packages/web/web-fetch-http/src/provider.ts:readBody+0` | packages/web/web-fetch-http/src/provider.ts | 128–128 | 先 classifyContentType 再封顶读取 |
| 18 | `packages/web/web-fetch-http/src/provider.ts:readCapped+0` | packages/web/web-fetch-http/src/provider.ts | 174–174 | Content-Length 已知超限立即拒；流式超限裁断 |
| 19 | `packages/web/web-fetch-http/src/transport-failure.ts:classifyTransportFailure+0` | packages/web/web-fetch-http/src/transport-failure.ts | 78–78 | 传输失败归类成结构化 WebError |
| 20 | `packages/web/web-deepseek-api/src/index.ts:resolveTarget+0` | packages/web/web-deepseek-api/src/index.ts | 164–164 | 凭证归组：endpoint + key/account 选择 |
| 21 | `packages/web/web-deepseek-api/src/search.ts:DeepSeekSearchApiProvider+0` | packages/web/web-deepseek-api/src/search.ts | 70–135 | `deepseek-search-api` provider、每秒滑窗限流 |
| 22 | `packages/web/web-deepseek-api/src/search.ts:mapSearchResponse+0` | packages/web/web-deepseek-api/src/search.ts | 48–48 | API 响应 → WebSearchResult |
| 23 | `packages/web/web-deepseek-api/src/search.ts:boundedQuestion+0` | packages/web/web-deepseek-api/src/search.ts | 158–158 | ori_question 截到 128 字符 |
| 24 | `packages/web/web-deepseek-api/src/fetch.ts:DeepSeekFetchApiProvider+0` | packages/web/web-deepseek-api/src/fetch.ts | 28–60 | `deepseek-fetch-api` provider |
| 25 | `packages/web/web-deepseek-api/src/transport.ts:searchEndpointError+0` | packages/web/web-deepseek-api/src/transport.ts | 257–259 | 非 JSON / 畸形错误体的通用叙述（命名 endpoint + 配置指引） |
| 26 | `packages/web/web-deepseek-api/src/transport.ts:searchAborted+0` | packages/web/web-deepseek-api/src/transport.ts | 362–362 | abort 判定 |
| 27 | `packages/web/web-search-deepseek/src/provider.ts:DeepSeekSearchProvider+0` | packages/web/web-search-deepseek/src/provider.ts | 200–360 | `deepseek-official`：Messages 原生 `web_search_20250305` |
| 28 | `packages/web/tool-web/src/search.ts:parseSearchArgs+0` | packages/web/tool-web/src/search.ts | 53–56 | queries / maxResults 上限校验 |
| 29 | `packages/web/tool-web/src/search.ts:formatSearchOutput+0` | packages/web/tool-web/src/search.ts | 87–87 | 模型可见文本格式 |
| 30 | `packages/web/tool-web/src/search.ts:presentSearchCall+0` | packages/web/tool-web/src/search.ts | 117–117 | 调用侧卡片呈现 |
| 31 | `packages/web/tool-web/src/search.ts:searchMetaFromValue+0` | packages/web/tool-web/src/search.ts | 188–188 | 从结果值抽卡片 meta |
| 32 | `packages/web/tool-web/src/search.ts:searchMetaFromResult+0` | packages/web/tool-web/src/search.ts | 214–214 | 从 provider 结果抽卡片 meta |
| 33 | `packages/web/tool-web/src/search.ts:presentSearchResult+0` | packages/web/tool-web/src/search.ts | 239–239 | 结果侧卡片呈现 |
| 34 | `packages/web/tool-web/src/search.ts:applyWebSearchTool+0` | packages/web/tool-web/src/search.ts | 349–356 | `web_search` 工具注册入口 |
| 35 | `packages/web/tool-web/src/fetch.ts:parseFetchArgs+0` | packages/web/tool-web/src/fetch.ts | 108–108 | 无 timeout 参数：调用 budget 是唯一超时来源 |
| 36 | `packages/web/tool-web/src/fetch.ts:exceedsConversionDepth+0` | packages/web/tool-web/src/fetch.ts | 158–158 | HTML 嵌套深度 > 512 先扫、超限正文省略 |
| 37 | `packages/web/tool-web/src/fetch.ts:renderBody+0` | packages/web/tool-web/src/fetch.ts | 244–244 | HTML→Markdown（domino + turndown） |
| 38 | `packages/web/tool-web/src/fetch.ts:computeFetchOutput+0` | packages/web/tool-web/src/fetch.ts | 330–330 | 输出封顶 + 截断脚注追加判定 |
| 39 | `packages/web/tool-web/src/fetch.ts:formatFetchOutput+0` | packages/web/tool-web/src/fetch.ts | 348–348 | 最终文本组装 |
| 40 | `packages/web/tool-web/src/fetch.ts:presentFetchCall+0` | packages/web/tool-web/src/fetch.ts | 358–358 | 调用侧卡片呈现 |
| 41 | `packages/web/tool-web/src/fetch.ts:fetchMetaFromValue+0` | packages/web/tool-web/src/fetch.ts | 394–394 | `{url, statusCode, truncated}` meta |
| 42 | `packages/web/tool-web/src/fetch.ts:fetchMetaFromResult+0` | packages/web/tool-web/src/fetch.ts | 406–406 | provider-only truncated 并入 meta |
| 43 | `packages/web/tool-web/src/fetch.ts:presentFetchResult+0` | packages/web/tool-web/src/fetch.ts | 425–425 | 结果侧卡片呈现 |
| 44 | `packages/web/tool-web/src/fetch.ts:applyWebFetchTool+0` | packages/web/tool-web/src/fetch.ts | 452–452 | `web_fetch` 工具注册入口 |

### 3.2 配置与选择规则

`packages/web/web/src/index.ts:WebRuntimeConfig+0`：两个字段都是 `Volatile<string | undefined>`——`searchProvider`、`fetchProvider`。每次操作读当前值 ⇒ Settings 改动下一次调用生效，不重装服务。**运维覆盖必须喂同一组字段**：`$DSH_WEB_SEARCH_PROVIDER` / `$DSH_WEB_FETCH_PROVIDER` 等价于配置项（`this.searchProviderEnv`），不是隐藏的优先级链。

选择实现（`packages/web/web/src/index.ts`）：`selectSearchProvider+0`（先 `configuredId = config.searchProvider.get() ?? searchProviderEnv`，再按 `llmProvider ∈ {deepseek-official, deepseek-account}` 决定 preferredId）与 `selectFetchProvider+0`（fetch 没有路由偏好，只有 configured）共用文件内私有 `resolveProvider`：

| 情形 | 结果 |
|---|---|
| configured 已注册且 `available()` | 该 provider |
| configured 未注册 | `WEB_PROVIDER_CONFIGURED_MISSING` |
| configured 注册但 `!available()` | `WEB_PROVIDER_CONFIGURED_UNAVAILABLE` |
| 未配置、偏好 provider 可用 | 偏好 provider（search 专有） |
| 未配置、恰好一个 usable | 它 |
| 未配置、多个 usable | `WEB_PROVIDER_AMBIGUOUS`（消息里列出 ids 并建议显式配置） |
| 未配置、零 usable | `WEB_PROVIDER_UNAVAILABLE` |

### 3.3 两个就绪谓词

`packages/web/web/src/index.ts:searchReady+0` / `packages/web/web/src/index.ts:fetchReady+0` → 私有 `selectedProviderReady`：调用 selection；**selection 抛 ⇒ 返回 true**（注释：操作被真正调用时会surface同一个失败）；provider 没有 `ready()` ⇒ 视为 ready；否则返回 provider 的答案。两个谓词都不做网络调用。这就是 tool-web 的工具可见性判据。

### 3.4 provider 接口与结果词汇

`WebSearchProvider` / `WebFetchProvider`（`packages/web/web/src/types.ts`）：`id`（能力种类内唯一）、可选 `title`、可选 `description: LocalizedText`（provider 选择器展示「适合什么、花什么钱」）、`available()`（廉价本地检查，禁网络）、可选 `ready?(llmProvider)`（只查配置，禁网络，省略即 ready）、`search/fetch(request, signal)`。

`WebSearchRequest`：`query`（一次请求一个查询，消费者可发多次）、`maxResults`（tool-web 层传下来的上限——**seam 在回程兜底截断**，provider 若 API 支持 count 应在请求层自己应用以省成本/延迟）、`llmProvider`（该 search 服务的模型请求路由 id；未配置时 seam 用它选择，与 `searchReady(llmProvider)` 同一套）。

`WebSearchResult`：`content?`（provider 生成的答案/摘要——DeepSeek 的 Search API 不返回，能生成答案的 provider 放这里）、`sources`（已按 maxResults 截断）、`truncated`（seam 剪过才为真）。`WebSearchSource`：`url` 必有；`title/snippet/summary/publishedAt` 可选——**强迫适配器编造这些字段等于让 seam 说谎**（有的 provider 只给 URL）；tool-web 展示用 `title ?? hostname(url)`。

`WebFetchRequest` 故意不含 timeout/format/prompt/extraction 控制：取消是执行参数，呈现与更高层 LLM 关切属于安全检索之外。`WebFetchResult`：`url`（允许的重定向之后的最终 URL）、`statusCode`（**非 2xx 是结果不是抛**）、`body: WebFetchBody`、`truncated`（provider 封顶解码正文时为真）。

`WebFetchBody` 是 **CLOSED discriminated union**（seam 拥有，`kind: 'html' | 'text'`）：provider 决定 kind、tool-web 渲染；新增 kind 是一次跨已知包的协同改动而非插件扩展；消费者 `switch` 到 `default: assertNever(...)`，加 kind 会在每个消费者处编译失败。每支保持独立对象字面量，即使字段重合——某支可以长出新字段。

`web/providers-changed`（`Events` merge，`@mode emit`）：注册/dispose 提交后 fire，无载荷；消费者重读 `listProviders()`（Remote `web/listProviders`）；观察者失败被 containment，不能否决注册变更。`WebError extends HarnessError`：code 是 machine-routable 开放字符串，消费者必须容忍 provider 专属 code。

---

## 4. providers

### 4.1 本机 HTTP(S)：`web-fetch-http`

策略半（`packages/web/web-fetch-http/src/policy.ts`）：`WEB_FETCH_MAX_URL_LENGTH = 2048`；`parseFetchUrl+0` 拒非 http/https（`WEB_INVALID_URL`）与 URL 内嵌账号密码（`WEB_BLOCKED_URL`）；`validateFetchUrl+0` = 长度 + `parseFetchUrl`（公网地址解析与连接 pinning 在其之后）；`isSameOrigin+0` = scheme+hostname+port 相同；`classifyContentType+0` → `'html' | 'text' | undefined`；`parseCharset+0` / `decoderForCharset+0`。

传输半（`packages/web/web-fetch-http/src/provider.ts`：`HttpFetchProvider+0`，id `LOCAL_FETCH_PROVIDER_ID = 'http'`）：

- `fetch()` 用 `using d = deadline(signal, limits.timeoutMs, 'WEB_FETCH_TIMEOUT')`——**区分本 provider 超时与调用方/外层 deadline 取消**。
- `followAndRead+0`：`redirect: 'manual'` 自己跟；先检查跳数预算（超 ⇒ `WEB_REDIRECT_BLOCKED`，消息含上限）；redirect 无 Location ⇒ `WEB_PROVIDER_ERROR`（不是可用资源，取消读取）；**每一跳重新 `validateFetchUrl`**——重定向不得成为通往账号密码/非 http(s)/超长 URL 的后门；跨源 ⇒ 不自动跟随，报「retry against that URL directly」。
- `requestOnce+0`：GET + 头部 + signal；传输失败经 `classifyTransportFailure`。
- `readBody+0`：先 `classifyContentType`（不可解码的 kind ⇒ 报不支持的 content type）；`readCapped+0` 两条不同路径——**Content-Length 已知超上限 ⇒ 立即 `WEB_FETCH_TOO_LARGE`**；流式增长超上限 ⇒ 裁断（`truncatedByBytes`）而非拒绝（只把真正丢弃的字节算作截断；恰好填满剩余容量的 chunk 全保留并继续读到 EOF）。
- 解码：`decoder.decode(bytes, { stream: decoder.fatal && truncatedByBytes })`——**只有真实的字节裁断才允许不完整的 UTF-8 尾巴**。

### 4.2 DeepSeek Search/Fetch API：`web-deepseek-api`

注册 `deepseek-search-api` / `deepseek-fetch-api`（`packages/web/web-deepseek-api/src/index.ts`）；每个操作一次直连 API 请求，不带辅助模型请求。常量：`DEEPSEEK_WEB_API_BASE_URL`、`DEEPSEEK_DEFAULT_COUNT`（10）、`DEEPSEEK_SEARCH_REQUESTS_PER_SECOND`（5）。

配置（全 Volatile）：`count`（1–50，请求上限更小者胜）、`searchRequestsPerSecond`、`sendOriginalQuestion`（把触发搜索的用户问题截到 128 字符作为 `ori_question`，默认 true）、`searchBilling`/`fetchBilling`（`auto|account|api-key`，默认 auto）、`searchBaseURL`/`searchApiKeyEnv`/`fetchBaseURL`/`fetchApiKeyEnv`（某能力自带 endpoint/key ⇒ 只用它，不论 billing）。旧字段 `baseURL/apiKeyEnv/apiKey` 不是 schema 字段：能加载、无效果。

凭证归组（`resolveTarget+0` 及 `unresolved/misconfigured/misconfiguredDeployment/unresolvedSource` 族）：API key = 挂载 `deepseek-official` 路由的 key 发往其 origin，或没有该路由时 `DEEPSEEK_API_KEY` 发往 official base；账号凭证 = 挂载 `deepseek-account` 路由的 origin，无该路由时 `DEEPSEEK_BASE_URL` 命名的 origin（默认 official）。`auto` 跟随会话：最近一次模型请求用 `deepseek-account` ⇒ 账号凭证到该 origin；用 `deepseek-official` ⇒ API key；其他任何操作（含两条路由 id 但插件未挂载）⇒ API key，无 key 才用登录账号。**需要挂载路由而设置解析不出 ⇒ 失败，绝不改端点或换凭证**。两个 provider 在「下一次操作会没有凭证」时报告 not ready。

限流（`packages/web/web-deepseek-api/src/search.ts`：`DeepSeekSearchApiProvider+0`）：单调递增的窗口内请求起始时间数组（oldest first），`while (oldest < now - 1000)` 滑窗；发不出去时 `waitForRequestSlot(requestsPerSecond, signal)`——**等待计入调用方超时**；`abortableDelay` 让取消能打断等待。`mapSearchResponse+0` 把 API 响应映射成 `WebSearchResult`；`boundedQuestion+0` 截问题。

传输（`packages/web/web-deepseek-api/src/transport.ts`）：`USER_AGENT = 'deepseek-harness/0.0.1'`；POST；abort 判定链（已 abort / abort error ⇒ `searchAborted`）；非 JSON/畸形错误体（网关 5xx/429 常态）只能走 `searchEndpointError` 的通用叙述；错误文案命名 endpoint 并告诉模型用户能怎么配置。凭证解析跑在搜索的 cancellation signal 下（`abortableResolver` 族），已取消的搜索不会启动解析。

### 4.3 DeepSeek Messages 原生搜索：`web-search-deepseek`

注册 `deepseek-official`（`packages/web/web-search-deepseek/src/index.ts`）。默认常量（`packages/web/web-search-deepseek/src/provider.ts`）：`DEEPSEEK_DEFAULT_BASE_URL = 'https://api.deepseek.com/anthropic/v1'`（`/messages` 追加）、`DEEPSEEK_DEFAULT_MODEL = 'deepseek-v4-flash'`、`DEEPSEEK_DEFAULT_API_VERSION = '2023-06-01'`、`DEEPSEEK_DEFAULT_MAX_TOKENS = 4096`、`DEEPSEEK_DEFAULT_MAX_USES = 5`。

`DeepSeekSearchProvider+0`：`available()` = 有 apiKey 或有 `authorize`，且 `dispatchable(baseURL)`，且 maxTokens/maxUses 是正整数。`search()` 关键纪律：**整个操作只 snapshot 一次 options**——凭证解析要 await，settings 段在那次 await 里落了新值也不能把「旧段解析的 key 发到新段命名的 endpoint」（构造函数收的是 thunk 而非值，理由：重装 provider 换 endpoint 会让 seam 的选择在用户眼前闪）。请求体 `tools: [{ type: 'web_search_20250305', name: 'web_search', max_uses }]`；解析 `web_search_tool_result` 块里的 `web_search_result` 条目（去重 URL、跳过无 URL 的）；一个块都没有 ⇒ 报「请求可能没触发原生 web search」；`snippet` 缺失时由别处补。`web/deepseek-search-llm-request` 事件（model-visible 输入必须可重建）。成本描述（provider `description`，多语言）：无按次收费但每次搜索用额外模型 token。

---

## 5. 模型面：`packages/web/tool-web`

`packages/web/tool-web/src/index.ts`：`inject ['tools','web','systemPrompt','agents']`；`DEFAULT_WEB_TOOL_TIMEOUT_MS = 30_000`；`DEFAULT_FETCH_MAX_OUTPUT_CHARS = 200_000`（**刻意高于本机 provider 默认 100,000 字符正文上限**——留余量给自定义 provider 与渲染输出）。Config：`search`/`fetch` 开关、`searchMaxResults`（10）、`searchMaxQueries`（10）、`searchSummaryMaxChars`（800）、`fetchTimeoutMs`/`searchTimeoutMs`（30000）、`fetchMaxOutputChars`（200000）。工具常量在 `packages/web/tool-web/src/search.ts`：`WEB_SEARCH_MAX_RESULTS = 10`、`WEB_SEARCH_MAX_QUERIES = 10`、`WEB_SEARCH_SUMMARY_MAX_CHARS = 800`。

`search.ts`：`parseSearchArgs+0`（上限校验）；`formatSearchOutput+0`；`presentSearchCall+0`/`presentSearchResult+0` + `searchMetaFromValue+0`/`searchMetaFromResult+0`（opaque `JsonValue` meta 附在 tool result 上给 UI 卡片，**渲染文字与 meta 同源**，卡片不会与模型看到的文字不一致）；`applyWebSearchTool+0`。

`fetch.ts`：`parseFetchArgs+0`（无 timeout 参数——工具调用 budget 是唯一超时来源）；HTML→Markdown 走 domino parse + turndown，两条硬防御——`MAX_CONVERSION_DEPTH = 512`（`exceedsConversionDepth+0` 先扫，深嵌套让树与遍历超线性 ⇒ 超限的正文省略）与 `VOID_ELEMENTS`/`RAW_TEXT_ELEMENTS`（script/style/noscript 原文处理）；`renderBody+0`（输入字符封顶）→ `computeFetchOutput+0`（`truncated = result.truncated || rendered.sourceTruncated || prefix.length > maxOutputChars`；`TRUNCATION_FOOTER = '\n\n(Content truncated. Fetch a more specific URL or section for the full text.)'` 只在真有截断时追加，且极小 cap 时连脚注都被裁也不报错）；`formatFetchOutput+0`、`presentFetchCall+0`/`presentFetchResult+0` + `fetchMetaFromValue+0`/`fetchMetaFromResult+0`（`{url, statusCode, truncated}` = 有效截断，provider-only 的 truncated 也被并进来了）；`applyWebFetchTool+0`。

---

## 6. 错误与边界对照表

| 场景 | 结果 |
|---|---|
| 配置了 provider id 但没注册 | `WEB_PROVIDER_CONFIGURED_MISSING` |
| 配置的 provider 注册但不可用 | `WEB_PROVIDER_CONFIGURED_UNAVAILABLE` |
| 未配置、多个可用 provider | `WEB_PROVIDER_AMBIGUOUS`（列 ids，建议显式配置） |
| 未配置、没有可用 provider | `WEB_PROVIDER_UNAVAILABLE` |
| `searchReady`/`fetchReady` 遇 selection 失败 | 返回 **true**（操作自己报同一个结构化错误） |
| provider 无 `ready()` | 视为 ready |
| 工具已启用但 provider 不可用 | 工具仍可见；执行时 `WebError` |
| fetch URL 非法 / 非 http(s) | `WEB_INVALID_URL` |
| fetch URL 长度 > 2048 | `WEB_INVALID_URL`（含上限数字） |
| fetch URL 内嵌账号密码 | `WEB_BLOCKED_URL` |
| 跨源重定向 | 不跟随；报「retry against that URL directly」 |
| 重定向跳数超上限 | `WEB_REDIRECT_BLOCKED` |
| redirect 状态但无 Location | `WEB_PROVIDER_ERROR`（取消读取） |
| Content-Length 已知超上限 | `WEB_FETCH_TOO_LARGE`（立即拒） |
| 流式正文超上限 | 裁断 + `truncated: true`（不拒） |
| 不可解码的 Content-Type | provider 报不支持 |
| 本 provider 自己的超时 | `WEB_FETCH_TIMEOUT`（与调用方取消可区分） |
| Search API 每秒窗口已满 | 等待 slot；**等待计入调用方超时** |
| DeepSeek API 返回非 JSON 错误体 | `searchEndpointError` 通用叙述（命名 endpoint + 配置指引） |
| Messages 原生搜索没返回 `web_search_tool_result` 块 | 报错说明「可能未触发原生 web search」 |
| provider 下一次操作没有凭证 | `available()/ready()` 为 false ⇒ 工具对该 Agent 不可见 |
| 需要挂载路由但设置解析不出 | 失败（不改 endpoint、不换凭证） |
| `sources[]` 超过 `maxResults` | seam 兜底截断 + `truncated: true` |
| provider 只给 URL 不给 title/snippet | 合法；展示 `title ?? hostname(url)` |
| HTML 嵌套深度 > 512 | 该正文省略（防超线性） |
| fetch 输出超 `fetchMaxOutputChars` | 文本 + 截断脚注；卡片 meta 的 `truncated` 与文字一致 |
| `WebFetchBody` 新增 kind | 每个消费者 `assertNever` 编译失败（闭包联合设计） |
| 注册重复 provider id | `WEB_DUPLICATE_PROVIDER` |
| `listProviders` 里 provider 不可用 | 仍然列出（可用性不过滤列表） |

---

## 7. 与其他专题的关系

- 工具注册、executionMode、超时 budget、卡片呈现规则见 [`工具系统专题`](./工具系统专题.md)。
- `dsh-deepseek-auth`（凭证种类排序、account/official 路由挂载）与 Settings/凭证 seam 见 [`设置凭证与交互专题`](./设置凭证与交互专题.md)。
- `web/deepseek-search-llm-request` 等 model-visible 事件的持久化见 [`数据平面专题`](./数据平面专题.md)。
- 典型 provider 配置（models 指南口径）见 `docs/user/guide/providers.md` 与其中文对。