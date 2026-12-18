# 锚点台账

基准：`当前分支工作区磁盘状态`（含未提交改动），2026-12-18 重新统计。

生成与校验工具：`scripts/source-reader/ts_anchor.py`（单锚点）/ `scripts/source-reader/ts_sweep.py`（全库）。

**全库终验结果**（2026-12-18 14:29）：`files=34 unique_anchors=1019 BAD=0 BARE=0`（`docs/sourceReader/ docs/topics/` 合并校验）。

`verify-md-links`、`verify-md-wrap`、`verify-repository-references`、`verify-doc-budgets` 四项门禁同时通过。

---

## §1 总表

下表由 `ts_sweep.py` 逐篇实测得出：**唯一锚点**是去重后的带路径锚点数，**图**是 Mermaid 代码块数。

### 分层库 `docs/sourceReader/`

| 文档 | 唯一锚点 | 图 |
|---|---:|---:|
| 00-术语表与源码查找手册.md | 201 | 1 |
| 01-系统骨架与启动.md | 11 | 2 |
| 02-一次真实对话-主链路走读.md | 13 | 3 |
| 03-逐环节拆解-请求与工具流水线.md | 7 | 3 |
| 04-会话日志与数据模型.md | 13 | 3 |
| 05-启动与配置-Profile与Bundle.md | 6 | 3 |
| 06-边界与验证.md | 10 | 3 |
| 07-隐式知识清单.md | 26 | 1 |
| **合计** | **287** | **19** |

### 专题库 `docs/topics/`

| 文档 | 唯一锚点 | 图 |
|---|---:|---:|
| LLM服务与适配器专题.md | 62 | 1 |
| MCP与连接器专题.md | 51 | 1 |
| SDK与ACP专题.md | 44 | 4 |
| Shell与文件系统执行能力专题.md | 21 | 1 |
| Web客户端与UI架构专题.md | 23 | 2 |
| Web访问专题.md | 44 | 1 |
| 会话检索与压缩专题.md | 31 | 2 |
| 后台任务专题.md | 5 | 1 |
| 子代理与协作专题.md | 71 | 2 |
| 存储与附件专题.md | 23 | 2 |
| 工作流编排专题.md | 22 | 1 |
| 工具系统专题.md | 74 | 1 |
| 技能与文档专题.md | 3 | 2 |
| 插件管理专题.md | 50 | 6 |
| 数据平面专题.md | 36 | 0 |
| 浏览器工具专题.md | 9 | 3 |
| 消息驱动专题.md | 53 | 5 |
| 计划目标与交付物专题.md | 26 | 2 |
| 计算机使用专题.md | 52 | 2 |
| 设置凭证与交互专题.md | 61 | 2 |
| 语言服务专题.md | 39 | 2 |
| 遥测与反馈专题.md | 18 | 2 |
| **合计** | **818** | **45** |

**合并去重后**：`files=34 unique_anchors=1019 BAD=0 BARE=0`（同一锚点在多篇出现时只计一次，故小于两表之和）。

`README.md`、`anchor-ledger.md`、`coverage-inventory.md` 是导航与台账，不含源码锚点，不计入上表。

---

## §2 校验方式

### 单锚点

```sh
python3 scripts/source-reader/ts_anchor.py "packages/core/tools/src/index.ts:ToolsService.execute+0"
```

- 输出 `OK: <symbol> at line <n>` 表示通过。
- 输出 `NOT FOUND` 表示该符号不存在，或 `Class.member` 的成员不在那个类里。
- 输出 `OFFSET MISMATCH` 表示偏移越过了声明体的结束行（退出码 2）。
- 退出码：`0` 通过、`1` 找不到符号、`2` 偏移越界、`3` 文件不存在、`4` 格式错误。

`Class.member` 形式的锚点会在该类内部定位成员，因此文件里同名的局部变量或别的类里的同名方法不会误命中。`abstract`、无方法体的接口签名、getter/setter、属性都能识别。偏移按「声明行 + 声明体末行」判定：指向声明体内的任意行通过，越过闭合花括号报 `OFFSET MISMATCH`。

### 全库

```sh
python3 scripts/source-reader/ts_sweep.py docs/sourceReader/
```

- 汇总行形如 `files=N unique_anchors=M BAD=0 BARE=0`。
- `BAD` 是失效锚点数，`BARE` 是不带路径的裸锚点数——两者都必须是 0。
- **盲区**：sweep 只校验带路径的锚点，裸符号锚点（如 `` `WebServer.start+0` ``）不在其覆盖范围，需要人工或额外脚本核对。

---

## §3 本次重写修掉的系统性错误

01–06 篇在上一版中含 **187 个指向不存在符号的裸锚点**，全部已随重写清除。典型编造样本（均确认不存在）：

| 编造符号 | 实际情况 |
|---|---|
| `WebServer.start` / `setupRoutes` / `listen` / `authMiddleware` 等 | `WebServer` 只有 `register` / `registerUpgrade` / `registerFallback` / `getOrigin` / `readResource` / `tapIndex` / `renderIndex` 等 |
| `SandboxPolicy.checkPath` / `checkCommand` / `checkDomain` / `checkEnv` | 真实类是 `SandboxPolicyService`，方法为 `resolve` / `registerWritableRoot` / `overrideOf` |
| `SessionStore.create` / `createBranch` / `createCheckpoint` / `export` | `SessionStore` 的真实成员是 `prepare` / `enter` / `announce` / `flush` / `get` / `list`（`append` 在事件句柄上，不在 store 上） |
| `SessionPersistence.write` / `appendMessage` / `batchWrite` / `read` 等 | 真实抽象方法是 `create` / `open` / `flush` / `stat` / `list`，其余方法名不存在 |
| `LlmProvider.chat` / `stream` / `countTokens`、`LlmProviderRegistry.get` / `register` | 真实成员是 `LlmRuntime.stream` / `prepareCall` / `resolveModel` / `listModels`（`LlmRuntime.chat` 也不存在） |
| `TokenMeter.checkLimit` | 真实方法是 `measure` |
| `SystemPrompt.collectFragments` / `formatTools` / `truncateToBudget` 等一批 | `SystemPrompt` 存在 `assemble`；这批同族方法名不存在 |
| `PluginPackages.resolve` / `topoSort` / `mergeConfig` 等 | `PluginPackages` 无这些成员；profile 解析在 `loadProfile` |
| `ConfigEditor.get` / `patch` / `subscribe` / `validate` | 真实方法为 `patch`（仅此一个） |
| `bootApp()` | 不存在；真实入口是 `boot()` |
| `AgentLoop.run` | 不存在；真实入口是 `AgentLoop.create` |
| `bootApp()` / `AcpRuntime` / `PlanMode` / `GoalManager` | 均不存在（`McpClientHost` 例外：它是真实类，在 `packages/mcp/mcp-client/src/host.ts:McpClientHost+0`） |

**教训**：上一版锚点未经 `ts_anchor.py` 校验即写入，且裸符号不受 sweep 保护。本次重写后所有锚点均带完整路径，`BAD=0`。

---

## §4 维护约定

1. 新增锚点必须先跑 `ts_anchor.py` 单点验证，再写进文档。
2. 裸符号锚点（不带 `packages/...` 路径）不得作为唯一定位——它逃过 sweep 校验，是最容易腐烂的写法。
3. 抽象类只能用类级锚点，不要写不存在的抽象方法名。
4. 代码改动导致符号改名时，同步更新本文档 §1 与对应篇目的锚点。
5. 每次全库改动后跑一次 `ts_sweep.py`，把结果写进本文件 §1 上方的「全库终验结果」行。

---

*生成时间：2026-12-18 | 代码基准：当前分支工作区磁盘状态 | 完整模式 v2.0*
