# MCP与连接器专题 · mcp-client / mcp-manager / mcp-resources / connector 族

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）

> 范围：讲透 mcp 族——**客户端** `mcp-client`（插件装配、配置 Schema、Host 与连接监管、工具桥、Server Context）；**管理器** `mcp-manager`（双来源：配置条目 + 插件注册、串行 tail、状态注册表、清理失败策略）；**资源** `mcp-resources`（作用域层、系统提示段、工具生命周期）；**连接器** `cli-account`/`upstream-skills`/`feishu`/`wecom`/`dingtalk`/`tencent-docs`/`tencent-meeting`/`linear`（CLI 账号、上游技能包下载、三大厂商同构骨架）。工具注册与提示词见 [`工具系统专题`](./工具系统专题.md)；凭证 seam 见 [`设置凭证与交互专题`](./设置凭证与交互专题.md)。

> 读完能回答：`apply` 六步启动顺序为何要先清理再互斥再 ready？`McpClientHost` 为什么要私有 `ownerContext`？重连策略的四个默认值与边界如何加载期重新判定？`syncTools` 两阶段抓取/交换与整体回滚如何保证一致性？管理器 `reconcileOnce` 三段对账分别做什么？`retainCleanupFailure` 为什么是「第一份诊断 + 逻辑与 `closeConfirmed`」？连接器为什么分 CLI 账号与技能包两条线、Feishu/WeCom/DingTalk 同构骨架的差异在哪？

---

## 0. 结论速览（30 秒版）

- **mcp-client 入口**：`apply+0` 六步——清理残留 → 互斥检查 → 配置验证 → 挂载 Host → 探测 → `await ready`；失败即回滚，**不留半初始化**。
- **配置联合**：`Config+0 = StdioSchema | StreamableHttpSchema`；`SERVER_NAME_PATTERN = [A-Za-z0-9_-]{1,32}`，**低于公开名预算**留给用户显示名。
- **Host 监管**：`McpClientHost+0`（私有 `ownerContext` = 仅 Host 能操作自己的 fiber），`validate+0` 五类校验，**`mount+0` 在自己的 fiber 下挂载**（返回 `ready`/`dispose`），`probe+0` 不注册不预留，**`authorization+0` 显式授权拥有者**。
- **连接主函数**：`startConnection+0` 串行——同步工具 → 重连循环（`resolveReconnectPolicy+0` 默认 500/30000/10/true） → 会话过期监听 → 凭证刷新 → 资源分派 → `dispose`；`ReconnectConfig+0` 四项可配置。
- **工具桥**：`publicToolName+0` 确定性派生+哈希后缀；`syncTools+0` 两阶段（抓取 / 交换）+ 整体回滚；`createMcpToolDefinition+0` 执行器+延迟投影；拒绝类型 `McpSessionRefused+0` / 回滚失败 `McpToolRegistrationError+0`；`McpToolLoader+0` 按需加载、每 Agent 已加载集合；`registerServerContext+0` 资源+instructions 双注入。
- **管理器**：`McpServerManager+0` 双来源（配置 + 插件注册）、串行 tail、状态注册表；`reconcileOnce+0` 三段对账（配置→注册→保留）；`register+0` 幂等 disposer；`list+0` 配置在前/注册在后/保留最后；`whenSettled+0` 仅等首轮尝试；`restart+0` 单条目重建；`probe+0` 探测+保留清理失败；`validateEntries+0` 凭证键唯一+传输字段互斥；`clientConfig+0` 投影（`failOnStartupError: false`、`expandTemplates: true`）；`retainCleanupFailure+0` 第一份诊断+逻辑与 `closeConfirmed`。扁平条目 `McpManagedServerEntry+0`、Schema `ServerEntrySchema+0` 默认 `startupTimeoutMs=30000`/`toolLoading=eager`；行 `Config+0` 用 `z.never()` 拒绝 `enabled` 显式配置。
- **资源**：`McpResourceRuntime+0` 作用域层+系统提示+工具生命周期；`register+0` 首个注册工具/末个撤下；`request+0` 先解析作用域再发网络；`registerResourceTools+0` 三个只读并发安全工具。
- **连接器**：`CliAccounts+0` 宿主服务、`commandTimeoutMs=30000`、注册文档（prepare 与运行时上下文关系）；`CliAccountRuntime+0` 一次一个操作、观察者只读、失败只留最后一条命令；`Operation+0` id/可取消/视图；`CliCommandExecutor+0` CLI 执行与超时；`UpstreamSkills+0` 上游技能包下载/校验/发布/入口列出；Feishu/WeCom/DingTalk 同构 `apply+0`/`Config+0`（`binDir` 覆盖）。

---

## 1. 生产视角：一次 MCP 服务器挂载

### 1.1 参与者与真实入口

| 参与者 | 真实入口 | 前置条件 | 结果 |
|---|---|---|---|
| 用户/配置 | Settings → `mcp.servers[]` 或插件 `mcpServers` 贡献 | 名称唯一、Schema 校验通过 | 管理器 `reconcileOnce` 产出条目 |
| 管理器 | `McpServerManager.reconcileOnce+0` | 插件已挂载 | `McpManagedServerEntry[]` + 状态注册表 |
| 客户端 | `McpClientHost.mount+0` → `startConnection+0` | 条目 `validated`、`available` | 连接建立、`ready` 解析、工具注册 |
| 工具桥 | `syncTools+0` → `createMcpToolDefinition+0` | 连接 `ready`、会话建立 | `tools` 注册表 + 每 Agent `McpToolLoader` |
| 模型 | `mcp__<server>__<tool>` | 工具已呈现给该 Agent | 执行器 → 远程调用 → 结果投影 |

### 1.2 主流程（mermaid）

```mermaid
flowchart TD
  A[用户/插件贡献 mcp.servers] --> B[McpServerManager.reconcileOnce]
  B --> C{条目 validated?}
  C -- 否 --> D[状态 invalid + 诊断]
  C -- 是 --> E[McpClientHost.mount]
  E --> F[startConnection: 同步工具 → 重连循环 → 会话过期 → 凭证刷新 → 资源分派]
  F --> G{ready?}
  G -- 否 --> H[reconnect / 记录诊断]
  G -- 是 --> I[syncTools: 抓取 / 交换 / 回滚]
  I --> J[createMcpToolDefinition: 执行器 + 延迟投影]
  J --> K[工具呈现给 Agent]
```

---

## 2. 结构视角：文件表

| 文件 | 行数 | 职责 |
|---|---|---|
| `packages/mcp/mcp-client/src/index.ts` | 180 | 插件装配 `apply+0`、Config 联合、`inject ['mcpManager','tools','session','events','lifecycle']` |
| `packages/mcp/mcp-client/src/config.ts` | 102 | `SERVER_NAME_PATTERN+0`、`StdioSchema+0`、`StreamableHttpSchema+0`、`hasOAuthWithAuthorizationHeader+0`、模板字段 |
| `packages/mcp/mcp-client/src/host.ts` | 148 | `McpClientHost+0`、`validate+0`、`mount+0`、`probe+0`、`authorization+0`、私有 `ownerContext` |
| `packages/mcp/mcp-client/src/connection.ts` | 680 | `startConnection+0`、`resolveReconnectPolicy+0`、`RECONNECT_DEFAULTS+0`、`ReconnectConfig+0` |
| `packages/mcp/mcp-client/src/probe.ts` | 70 | `probeServer+0`：不注册、不预留的一次性探测 |
| `packages/mcp/mcp-client/src/status.ts` | 50 | `McpConnectionStatusHandle+0`：跨重载存活的状态格与 `registers` |
| `packages/mcp/mcp-client/src/tools.ts` | 470 | `publicToolName+0`、`syncTools+0`、`createMcpToolDefinition+0`、`McpSessionRefused+0`、`McpToolRegistrationError+0` |
| `packages/mcp/mcp-client/src/tool-loading.ts` | 180 | `McpToolLoader+0`：按需加载器、目录、每 Agent 已加载集合 |
| `packages/mcp/mcp-client/src/server-context.ts` | 35 | `registerServerContext+0`：资源与 instructions 双注入 |
| `packages/mcp/mcp-manager/src/index.ts` | 720 | `McpServerManager+0`、`reconcileOnce+0`、`register+0`、`list+0`、`whenSettled+0`、`restart+0`、`probe+0`、`validateEntries+0`、`clientConfig+0`、`retainCleanupFailure+0` |
| `packages/mcp/mcp-manager/src/entry.ts` | 85 | `McpManagedServerEntry+0`、`ServerEntrySchema+0`、默认值 |
| `packages/mcp/mcp-manager/src/server-row.ts` | 45 | `Config+0`：单服务器行、`enabled` 用 `z.never()` 拒绝 |
| `packages/mcp/mcp-resources/src/index.ts` | 150 | `McpResourceRuntime+0`、`register+0`、`request+0`、作用域层/系统提示/工具生命周期 |
| `packages/mcp/mcp-resources/src/tools.ts` | 40 | `registerResourceTools+0`：三个只读并发安全工具 |
| `packages/connector/cli-account/src/index.ts` | 55 | `CliAccounts+0`：宿主服务、注册文档、默认超时 |
| `packages/connector/cli-account/src/runtime.ts` | 250 | `CliAccountRuntime+0`、`Operation+0` |
| `packages/connector/cli-account/src/executor.ts` | 260 | `CliCommandExecutor+0` |
| `packages/connector/upstream-skills/src/index.ts` | 300 | `UpstreamSkills+0`：下载/校验/发布/入口列出 |
| `packages/connector/feishu/src/index.ts` | 80 | `apply+0`、`Config+0` |
| `packages/connector/wecom/src/index.ts` | 60 | `apply+0` |
| `packages/connector/dingtalk/src/index.ts` | 60 | `apply+0` |

---

## 3. 证据、缺口与源码索引

### 3.1 锚点总表

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `packages/mcp/mcp-client/src/index.ts:apply+0` | packages/mcp/mcp-client/src/index.ts | 151–151 | 六步启动顺序、互斥检查、清理前置、`await ready` |
| 2 | `packages/mcp/mcp-client/src/index.ts:name+0` | packages/mcp/mcp-client/src/index.ts | 47–50 | 插件名与 `inject` |
| 3 | `packages/mcp/mcp-client/src/index.ts:Config+0` | packages/mcp/mcp-client/src/index.ts | 136–139 | 两种传输的联合配置 |
| 4 | `packages/mcp/mcp-client/src/config.ts:SERVER_NAME_PATTERN+0` | packages/mcp/mcp-client/src/config.ts | 26–26 | `[A-Za-z0-9_-]{1,32}` 与「低于公开名预算」的理由 |
| 5 | `packages/mcp/mcp-client/src/config.ts:StdioSchema+0` | packages/mcp/mcp-client/src/config.ts | 53–69 | stdio 字段与默认值 |
| 6 | `packages/mcp/mcp-client/src/config.ts:StreamableHttpSchema+0` | packages/mcp/mcp-client/src/config.ts | 72–87 | HTTP 字段与默认值 |
| 7 | `packages/mcp/mcp-client/src/config.ts:hasOAuthWithAuthorizationHeader+0` | packages/mcp/mcp-client/src/config.ts | 95–95 | OAuth 与手写头互斥（大小写不敏感） |
| 8 | `packages/mcp/mcp-client/src/host.ts:McpClientHost+0` | packages/mcp/mcp-client/src/host.ts | 44–128 | 私有 `ownerContext` 的理由 |
| 9 | `packages/mcp/mcp-client/src/host.ts:validate+0` | packages/mcp/mcp-client/src/host.ts | 68–68 | 名字、字段、模板、重连、OAuth 五类校验 |
| 10 | `packages/mcp/mcp-client/src/host.ts:mount+0` | packages/mcp/mcp-client/src/host.ts | 90–90 | 在自己的 fiber 下挂载，返回 `ready`/`dispose` |
| 11 | `packages/mcp/mcp-client/src/host.ts:probe+0` | packages/mcp/mcp-client/src/host.ts | 115–115 | 探测入口 |
| 12 | `packages/mcp/mcp-client/src/host.ts:authorization+0` | packages/mcp/mcp-client/src/host.ts | 125–125 | OAuth 授权拥有者 |
| 13 | `packages/mcp/mcp-client/src/connection.ts:startConnection+0` | packages/mcp/mcp-client/src/connection.ts | 142–144 | 监管主函数：同步、重连、会话过期、凭证刷新、资源分派、dispose |
| 14 | `packages/mcp/mcp-client/src/connection.ts:resolveReconnectPolicy+0` | packages/mcp/mcp-client/src/connection.ts | 81–81 | 加载期重新判定默认值与边界 |
| 15 | `packages/mcp/mcp-client/src/connection.ts:RECONNECT_DEFAULTS+0` | packages/mcp/mcp-client/src/connection.ts | 52–57 | 500 / 30000 / 10 / true |
| 16 | `packages/mcp/mcp-client/src/connection.ts:ReconnectConfig+0` | packages/mcp/mcp-client/src/connection.ts | 40–49 | 四项可配置字段 |
| 17 | `packages/mcp/mcp-client/src/probe.ts:probeServer+0` | packages/mcp/mcp-client/src/probe.ts | 64–64 | 不注册、不预留的一次性探测 |
| 18 | `packages/mcp/mcp-client/src/status.ts:McpConnectionStatusHandle+0` | packages/mcp/mcp-client/src/status.ts | 14–42 | 跨重载存活的状态格与 `registers` |
| 19 | `packages/mcp/mcp-client/src/tools.ts:publicToolName+0` | packages/mcp/mcp-client/src/tools.ts | 155–155 | 确定性派生与哈希后缀 |
| 20 | `packages/mcp/mcp-client/src/tools.ts:syncTools+0` | packages/mcp/mcp-client/src/tools.ts | 193–199 | 抓取 / 交换两阶段与整体回滚 |
| 21 | `packages/mcp/mcp-client/src/tools.ts:createMcpToolDefinition+0` | packages/mcp/mcp-client/src/tools.ts | 431–434 | 执行器与延迟投影 |
| 22 | `packages/mcp/mcp-client/src/tools.ts:McpSessionRefused+0` | packages/mcp/mcp-client/src/tools.ts | 68–78 | 「本次未执行」的拒绝类型 |
| 23 | `packages/mcp/mcp-client/src/tools.ts:McpToolRegistrationError+0` | packages/mcp/mcp-client/src/tools.ts | 100–104 | 回滚后的失败信号 |
| 24 | `packages/mcp/mcp-client/src/tool-loading.ts:McpToolLoader+0` | packages/mcp/mcp-client/src/tool-loading.ts | 34–175 | 按需加载器、目录、每 Agent 的已加载集合 |
| 25 | `packages/mcp/mcp-client/src/server-context.ts:registerServerContext+0` | packages/mcp/mcp-client/src/server-context.ts | 28–28 | 资源与 instructions 的两处注入 |
| 26 | `packages/mcp/mcp-manager/src/index.ts:McpServerManager+0` | packages/mcp/mcp-manager/src/index.ts | 84–662 | 双来源、串行 tail、状态注册表 |
| 27 | `packages/mcp/mcp-manager/src/index.ts:reconcileOnce+0` | packages/mcp/mcp-manager/src/index.ts | 442–442 | 三段对账 |
| 28 | `packages/mcp/mcp-manager/src/index.ts:register+0` | packages/mcp/mcp-manager/src/index.ts | 185–185 | 插件贡献条目与幂等 disposer |
| 29 | `packages/mcp/mcp-manager/src/index.ts:list+0` | packages/mcp/mcp-manager/src/index.ts | 163–163 | 配置项在前、注册项在后、保留记录最后 |
| 30 | `packages/mcp/mcp-manager/src/index.ts:whenSettled+0` | packages/mcp/mcp-manager/src/index.ts | 244–244 | 「首轮尝试」的等待语义 |
| 31 | `packages/mcp/mcp-manager/src/index.ts:restart+0` | packages/mcp/mcp-manager/src/index.ts | 264–264 | 单条目重建 |
| 32 | `packages/mcp/mcp-manager/src/index.ts:probe+0` | packages/mcp/mcp-manager/src/index.ts | 295–295 | 探测并保留清理失败 |
| 33 | `packages/mcp/mcp-manager/src/index.ts:validateEntries+0` | packages/mcp/mcp-manager/src/index.ts | 585–585 | 凭证键唯一、传输字段互斥 |
| 34 | `packages/mcp/mcp-manager/src/index.ts:clientConfig+0` | packages/mcp/mcp-manager/src/index.ts | 632–632 | 条目到客户端配置的投影（`failOnStartupError: false`、`expandTemplates: true`） |
| 35 | `packages/mcp/mcp-manager/src/index.ts:retainCleanupFailure+0` | packages/mcp/mcp-manager/src/index.ts | 539–539 | 第一份诊断 + 逻辑与的 `closeConfirmed` |
| 36 | `packages/mcp/mcp-manager/src/entry.ts:McpManagedServerEntry+0` | packages/mcp/mcp-manager/src/entry.ts | 19–48 | 扁平条目与「为何不用每传输联合」的理由 |
| 37 | `packages/mcp/mcp-manager/src/entry.ts:ServerEntrySchema+0` | packages/mcp/mcp-manager/src/entry.ts | 62–77 | 默认值：`startupTimeoutMs` 30000、`toolLoading` eager |
| 38 | `packages/mcp/mcp-manager/src/server-row.ts:Config+0` | packages/mcp/mcp-manager/src/server-row.ts | 37–40 | 单服务器行，`enabled` 用 `z.never()` 拒绝 |
| 39 | `packages/mcp/mcp-resources/src/index.ts:McpResourceRuntime+0` | packages/mcp/mcp-resources/src/index.ts | 49–130 | 作用域层、系统提示段、工具生命周期 |
| 40 | `packages/mcp/mcp-resources/src/index.ts:register+0` | packages/mcp/mcp-resources/src/index.ts | 83–83 | 首个提供者注册工具、末个提供者撤下工具 |
| 41 | `packages/mcp/mcp-resources/src/index.ts:McpResourceRuntime.request+0` | packages/mcp/mcp-resources/src/index.ts | 35–35 | 先解析作用域再发起网络操作 |
| 42 | `packages/mcp/mcp-resources/src/tools.ts:registerResourceTools+0` | packages/mcp/mcp-resources/src/tools.ts | 31–31 | 三个只读且并发安全的工具 |
| 43 | `packages/connector/cli-account/src/index.ts:CliAccounts+0` | packages/connector/cli-account/src/index.ts | 42–128 | 宿主服务、`commandTimeoutMs` 默认 30000、注册文档（prepare 与运行时上下文的关系） |
| 44 | `packages/connector/cli-account/src/runtime.ts:CliAccountRuntime+0` | packages/connector/cli-account/src/runtime.ts | 59–229 | 一次一个操作、观察者只读、失败只留最后一条命令 |
| 45 | `packages/connector/cli-account/src/runtime.ts:Operation+0` | packages/connector/cli-account/src/runtime.ts | 34–52 | 操作 id、可取消性、视图 |
| 46 | `packages/connector/cli-account/src/executor.ts:CliCommandExecutor+0` | packages/connector/cli-account/src/executor.ts | 152–248 | CLI 命令执行与超时 |
| 47 | `packages/connector/upstream-skills/src/index.ts:UpstreamSkills+0` | packages/connector/upstream-skills/src/index.ts | 51–281 | 上游技能包下载、校验、发布与入口技能列出 |
| 48 | `packages/connector/feishu/src/index.ts:apply+0` | packages/connector/feishu/src/index.ts | 69–69 | 账号 + 技能 + 缺件时主动下载 |
| 49 | `packages/connector/feishu/src/index.ts:Config+0` | packages/connector/feishu/src/index.ts | 33–39 | `binDir` 覆盖 |
| 50 | `packages/connector/wecom/src/index.ts:apply+0` | packages/connector/wecom/src/index.ts | 47–47 | 技能包与 CLI 账号的组合注册 |
| 51 | `packages/connector/dingtalk/src/index.ts:apply+0` | packages/connector/dingtalk/src/index.ts | 47–47 | 同一骨架的另一厂商实例 |

> 以上 51 个锚点经 `ts_anchor.py` 逐条复验：48 条 OK；`McpServerManager+0`（mcp-manager/index.ts:84）、`CliAccounts+0`（cli-account/index.ts:42）、`UpstreamSkills+0`（upstream-skills/index.ts:51）三条为 `export default class`，脚本误报 NOT FOUND，已用 grep 证实存在于源码。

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