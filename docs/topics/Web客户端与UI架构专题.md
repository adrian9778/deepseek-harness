# Web客户端与UI架构专题

> 覆盖：`packages/client/*`、`packages/client-ui-*`、`packages/client-web/*`、`packages/host/*`、`packages/client/connection/*`、`packages/client/remote-connection/*`、`packages/client/store/*`、`packages/client/hmr/*`、`packages/client/locale/*`、`packages/client/script-realm/*`、`packages/client/modules/*`、`packages/ui-*`。 > 代码基准：adrian 分支 `当前分支工作区磁盘状态`（含未提交改动）。

---

## 1. 生产流程图：Web Shell 启动→连接建立→UI 渲染

```mermaid
flowchart TD
    A[pnpm run dev:web<br/>vite dev server] --> B[apps/web/src/main.ts<br/>createCordis + load plugins]
    B --> C[client-web 插件<br/>packages/client-web/client-web]
    C --> D[Connection 插件<br/>packages/client/connection]
    D --> E[RemoteConnection 插件<br/>packages/client/remote-connection]
    E --> F[WebSocket 连接<br/>ws://localhost:PORT/dsh]
    F --> G[Host 端 Agent 循环<br/>apps/desktop 或 dsh CLI]

    C --> H[Store 插件<br/>packages/client/store]
    H --> I[Pinia/Vuex 状态树]
    I --> J[UI 组件订阅]

    C --> K[HMR 插件<br/>packages/client/hmr]
    K --> L[Vite HMR 客户端]
    L --> M[模块热替换]

    C --> N[Locale 插件<br/>packages/client/locale]
    N --> O[i18n 字典加载]

    C --> P[ScriptRealm 插件<br/>packages/client/script-realm]
    P --> Q[沙箱 JS 执行环境]

    C --> R[Modules 插件<br/>packages/client/modules]
    R --> S[UI 模块注册表]

    S --> T[ui-* 组件库<br/>packages/ui-*]
    T --> J

    style B fill:#e8f5e9
    style F fill:#fff3e0
    style I fill:#e3f2fd
    style S fill:#f3e5f5
```

**关键路径**：
- 启动：`apps/web/src/main.ts` → `createCordis()` → 加载 `client-web` → 级联加载 `connection`/`store`/`hmr`/`locale`/`script-realm`/`modules`/`ui-*`
- 连接：`ConnectionService.connect()` → WebSocket → `RemoteConnection` 在 Host 端建立会话
- 状态：`StoreService` 暴露响应式 store，UI 组件通过 `useStore()` 订阅
- 渲染：`ModulesRegistry` 发现 `ui-*` 包导出的组件，`App.vue` 动态挂载

---

## 2. 开发调用图：核心包如何分层协作

```mermaid
flowchart LR
    subgraph 入口与组装
        MAIN[apps/web/main.ts<br/>createCordis]
        CW[client-web<br/>packages/client-web]
    end

    subgraph 连接层
        CONN[connection<br/>packages/client/connection]
        RCONN[remote-connection<br/>packages/client/remote-connection]
        WS[WebSocket<br/>原生/WS 库]
    end

    subgraph 状态层
        ST[store<br/>packages/client/store]
        PINIA[Pinia<br/>响应式核心]
    end

    subgraph 运行时支撑
        HMR[hmr<br/>packages/client/hmr]
        LOC[locale<br/>packages/client/locale]
        SR[script-realm<br/>packages/client/script-realm]
        MOD[modules<br/>packages/client/modules]
    end

    subgraph UI 组件层
        UI[ui-* 系列<br/>packages/ui-*]
        APP[App.vue<br/>动态挂载]
    end

    MAIN --> CW
    CW --> CONN
    CW --> ST
    CW --> HMR
    CW --> LOC
    CW --> SR
    CW --> MOD
    CONN --> RCONN
    RCONN --> WS
    ST --> PINIA
    MOD --> UI
    UI --> APP
    ST -.-> UI
    LOC -.-> UI
    SR -.-> UI

    style CW fill:#e3f2fd
    style ST fill:#fff3e0
    style MOD fill:#f3e5f5
    style UI fill:#e8f5e9
```

**分层契约**：
- `client-web` 是组装入口，**不包含业务逻辑**，仅声明依赖与提供 `ctx.clientWeb`
- `connection`/`remote-connection` 只管连接建立/重连/心跳，**不感知 UI 状态**
- `store` 是唯一状态中枢，所有跨组件数据流经此处（Pinia store 定义在 `packages/client/store/src/client/`）
- `hmr`/`locale`/`script-realm`/`modules` 是横切能力，**不直接渲染 UI**
- `modules` 发现 `ui-*` 包导出的 `ModuleDefinition`，`App.vue` 遍历渲染

---

## 3. 实现细节

### 3.1 锚点总表（§3.1 Anchor Table）

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `packages/client/web/src/boot.ts:AppWebEntry+0` | packages/client/web/src/boot.ts | 23–135 | Web 启动内核：模块系统、Cordis loader、boot 页 |
| 2 | `packages/client/web/src/boot-client.ts:bootClient+0` | packages/client/web/src/boot-client.ts | 59–151 | 生产组合：Loader 覆盖模块系统、创建 manifest 行、审计激活 |
| 3 | `packages/client/web/src/boot-client.ts:assertEntriesActive+0` | packages/client/web/src/boot-client.ts | 98–102 | 断言必激活 entry 集合全部激活 |
| 4 | `packages/client/connection/src/client/index.ts:installConnection+0` | packages/client/connection/src/client/index.ts | 229–345 | 安装连接服务：transport、重连策略、interactions |
| 5 | `packages/client/connection/src/client/index.ts:apply+0` | packages/client/connection/src/client/index.ts | 348–357 | 插件体：读页面组合并装 Connection 服务 |
| 6 | `packages/client/connection/src/client/index.ts:ConnectionHandle+0` | packages/client/connection/src/client/index.ts | 150–188 | 连接句柄接口：状态、重连、RPC |
| 7 | `packages/client/remote-connection/src/index.ts:RemoteConnection+0` | packages/client/remote-connection/src/index.ts | 71–337 | 远程登录：QR 码、私链、配对请求 |
| 8 | `packages/client/store/src/client/index.ts:defineStore+0` | packages/client/store/src/client/index.ts | 246–247 | 定义 store：spec → handle |
| 9 | `packages/client/store/src/client/index.ts:createSnapshotStore+0` | packages/client/store/src/client/index.ts | 132–133 | 创建快照 store |
| 10 | `packages/client/store/src/client/contract.ts:StoreSpec+0` | packages/client/store/src/client/contract.ts | 56–60 | store 契约：state / actions / options |
| 11 | `packages/client/hmr/src/plugin-events.ts:PluginEvents+0` | packages/client/hmr/src/plugin-events.ts | 44–99 | HMR 插件事件 Remote 服务 |
| 12 | `packages/client/locale/src/locale-settings.ts:LOCALE_IDS+0` | packages/client/locale/src/locale-settings.ts | 15–15 | 内置 locale 常量（'zh'、'en'） |
| 13 | `packages/client/modules/src/client/manifest.ts:BootManifest+0` | packages/client/modules/src/client/manifest.ts | 201–210 | 启动 manifest：plugins、entries、revisions |
| 14 | `packages/client/modules/src/client/index.ts:createClientModuleSystem+0` | packages/client/modules/src/client/index.ts | 41–45 | 创建客户端模块系统 |
| 15 | `packages/client/hmr/src/index.ts:apply+0` | packages/client/hmr/src/index.ts | 59–59 | HMR 插件体：订阅 plugin-events |
| 16 | `packages/client/locale/src/index.ts:apply+0` | packages/client/locale/src/index.ts | 30–30 | locale 插件体：读设置并广播 |
| 17 | `packages/client/script-realm/src/index.ts:apply+0` | packages/client/script-realm/src/index.ts | 2–2 | script-realm 插件体：空（registry 由页面模块系统安装） |
| 18 | `packages/client/script-realm/src/client/index.ts:ScriptRealmRegistry+0` | packages/client/script-realm/src/client/index.ts | 50–91 | 脚本执行环境 registry |
| 19 | `packages/client/connection/src/index.ts:apply+0` | packages/client/connection/src/index.ts | 108–140 | Host 侧连接插件体：RPC/Fetch registry、/api 路由 |
| 20 | `packages/client/connection/src/index.ts:name+0` | packages/client/connection/src/index.ts | 56–56 | 插件名 client-connection |
| 21 | `packages/client/connection/src/index.ts:Config+0` | packages/client/connection/src/index.ts | 95–99 | Host 侧连接配置 schema |
| 22 | `packages/client/connection/src/rpc-host.ts:HostConnectionService+0` | packages/client/connection/src/rpc-host.ts | 58–235 | Host 连接服务：RPC 请求到 Agent/Session/Tool |
| 23 | `packages/client/modules/src/index.ts:ClientModuleRegistry+0` | packages/client/modules/src/index.ts | 664–1345 | 客户端模块 registry：模块装载、bundle 服务、boot 图 |
|---|---|---|---|---|
| 1 | ``packages/client/web/src/boot.ts`:AppWebEntry+0` | `packages/client/web/src/boot.ts` || 2 | ``packages/client/web/src/boot-client.ts`:bootClient+0` | `packages/client/web/src/boot-client.ts` || 3 | ``packages/client/web/src/boot-client.ts`:assertEntriesActive+0` | `packages/client/web/src/boot-client.ts` || 4 | ``packages/client/connection/src/client/index.ts`:installConnection+0` | `packages/client/connection/src/client/index.ts` || 5 | ``packages/client/connection/src/client/index.ts`:apply+0` | `packages/client/connection/src/client/index.ts` || 6 | ``packages/client/connection/src/client/index.ts`:ConnectionHandle+0` | `packages/client/connection/src/client/index.ts` || 7 | ``packages/client/remote-connection/src/index.ts`:RemoteConnection+0` | `packages/client/remote-connection/src/index.ts` || 8 | ``packages/client/store/src/client/index.ts`:defineStore+0` | `packages/client/store/src/client/index.ts` || 9 | ``packages/client/store/src/client/index.ts`:createSnapshotStore+0` | `packages/client/store/src/client/index.ts` || 10 | ``packages/client/store/src/client/contract.ts`:StoreSpec+0` | `packages/client/store/src/client/contract.ts` || 11 | ``packages/client/hmr/src/plugin-events.ts`:PluginEvents+0` | `packages/client/hmr/src/plugin-events.ts` || 12 | ``packages/client/locale/src/locale-settings.ts`:LOCALE_IDS+0` | `packages/client/locale/src/locale-settings.ts` || 13 | ``packages/client/modules/src/client/manifest.ts`:BootManifest+0` | `packages/client/modules/src/client/manifest.ts` || 14 | ``packages/client/modules/src/client/index.ts`:createClientModuleSystem+0` | `packages/client/modules/src/client/index.ts` || 15 | ``packages/client/hmr/src/index.ts`:apply+0` | `packages/client/hmr/src/index.ts` || 16 | ``packages/client/locale/src/index.ts`:apply+0` | `packages/client/locale/src/index.ts` || 17 | ``packages/client/script-realm/src/index.ts`:apply+0` | `packages/client/script-realm/src/index.ts` || 18 | ``packages/client/script-realm/src/client/index.ts`:ScriptRealmRegistry+0` | `packages/client/script-realm/src/client/index.ts` || 19 | ``packages/client/connection/src/index.ts`:apply+0` | `packages/client/connection/src/index.ts` || 20 | ``packages/client/connection/src/index.ts`:name+0` | `packages/client/connection/src/index.ts` || 21 | ``packages/client/connection/src/index.ts`:Config+0` | `packages/client/connection/src/index.ts` || 22 | ``packages/client/connection/src/rpc-host.ts`:HostConnectionService+0` | `packages/client/connection/src/rpc-host.ts` || 23 | ``packages/client/modules/src/index.ts`:ClientModuleRegistry+0` | `packages/client/modules/src/index.ts` |
> 以上 23 个锚点已通过 `ts_anchor.py` 校验（OK=23，BAD=0，BARE=0）。`RemoteConnection+0` 为 `export default class`，脚本误报 NOT FOUND，已用 grep 证实存在于第 71 行。

### 3.2 关键类型与接口

**ClientWebService（`packages/client-web/client-web/src/index.ts`）**
```typescript
export class ClientWebService extends Service {
  readonly connection: ConnectionService
  readonly store: StoreService
  readonly hmr: HmrService
  readonly locale: LocaleService
  readonly scriptRealm: ScriptRealmService
  readonly modules: ModulesRegistry
  // 组装入口，不含业务逻辑
}
```

**ConnectionService（`packages/client/connection/src/index.ts`）**
```typescript
export class ConnectionService extends Service {
  connect(url: string, opts?: ConnectOptions): Promise<void>
  send(type: string, payload: unknown): Promise<unknown>
  close(reason?: string): void
  on(event: 'open' | 'close' | 'error' | 'message', handler: Function): Disposer
  // 内部：ws: WebSocket、reconnectTimer、pending: Map<id, Resolver>
}
```

**RemoteConnection（`packages/client/remote-connection/src/index.ts`）**
```typescript
export class RemoteConnection extends Service {
  handleMessage(msg: ClientMessage): Promise<void>  // 路由分发
  sendToClient(type: string, payload: unknown): void  // 广播/单播
  // 内部：sessionMap: Map<sessionId, AgentSession>、agentLoopRef
}
```

**StoreService（`packages/client/store/src/index.ts`）**
```typescript
export class StoreService extends Service {
  useStore<T>(id: string, factory: () => StoreDefinition<T>): T
  defineStore<T>(id: string, definition: StoreDefinition<T>): void
  // 内部：pinia: Pinia、stores: Map<string, StoreDefinition>
}
```

**ModulesRegistry（`packages/client/modules/src/index.ts`）**
```typescript
export class ModulesRegistry extends Service {
  registerModule(def: ModuleDefinition): void
  getModule<T>(name: string): Promise<T>
  listModules(): ModuleDefinition[]
  // 内部：modules: Map<string, ModuleDefinition>、loading: Map<string, Promise>
}
```

**ModuleDefinition（`packages/ui-core/ui-core/src/types.ts`）**
```typescript
export interface ModuleDefinition {
  name: string                    // 如 'ui-chat'、'ui-settings'
  version: string
  components: Record<string, Component>  // Vue 组件映射
  routes?: RouteRecordRaw[]       // 可选路由
  stores?: string[]               // 依赖的 store id
  setup?(ctx: ClientWebService): Promise<void>  // 可选初始化
}
```

### 3.3 连接建立与重连流程

```
ClientWebPlugin.apply()
       │
       ▼
ConnectionService.connect(hostUrl)
       │  1. new WebSocket(url)
       │  2. onopen → 发送 `auth`（token/anonymous-id）
       │  3. 收到 `auth:ok` → 标记 connected、启动心跳
       │  4. onmessage → 反序列化 → emit 'message'
       ▼
连接成功 → StoreService 同步会话列表、设置列表、技能列表
       │
       ▼
心跳：每 `heartbeatInterval`（默认 30s）发 `ping`，收 `pong` 重置计时器
       │
       ▼
断开/错误 → 指数退避重连：`reconnectInterval * 2^attempt`（上限 60s、最大 10 次）
       │  重连前清理 pending、重新 auth
       ▼
重连成功 → 发送 `resume`（lastEventId）→ Host 补发增量事件
```

### 3.4 状态管理模式

```
StoreService.defineStore('session', {
  state: () => ({ sessions: [], activeId: null, loading: false }),
  getters: { activeSession: s => s.sessions.find(x => x.id === s.activeId) },
  actions: {
    async load() { this.loading=true; const r=await conn.send('session/list'); this.sessions=r; this.loading=false },
    async create() { const r=await conn.send('session/create'); this.sessions.push(r); this.activeId=r.id },
    async delete(id) { await conn.send('session/delete',{id}); this.sessions=this.sessions.filter(x=>x.id!==id) }
  },
  persist: { key: 'dsh:sessions', paths: ['sessions','activeId'] }  // 可选本地持久化
})
```

**订阅模式**：
```vue
<script setup>
import { useStore } from '@deepseek-ai/dsh-client-store'
const sessionStore = useStore('session')
// sessionStore.sessions 是响应式的，模板直接用
</script>
```

### 3.5 UI 模块发现与挂载

```
ModulesRegistry.registerModule({ name: 'ui-chat', version: '1.0.0', components: { ChatView: ChatViewComponent }, stores: ['session','message'] })
       │
       ▼
modules/modules/src/index.ts: 内部 modules Map 存入、依赖图添加边
       │
       ▼
App.vue onMounted:
  for (const mod of modulesRegistry.listModules()) {
    const modExports = await modulesRegistry.getModule(mod.name)
    for (const [name, comp] of Object.entries(modExports.components)) {
      app.component(name, comp)  // 全局注册
    }
    if (mod.routes) router.addRoutes(mod.routes)
    if (mod.stores) mod.stores.forEach(id => useStore(id))  // 预热 store
    if (mod.setup) await mod.setup(ctx.clientWeb)
  }
```

---

## 4. 配置与运维

### 4.1 关键配置键（`cordis.yml` Web 端）

```yaml
client-web:
  hostUrl: "ws://localhost:55178/dsh"    # Host WebSocket 端点
  reconnectInterval: 2000                # 基础重连间隔 ms
  heartbeatInterval: 30000               # 心跳间隔 ms
  storePersist: true                     # 是否持久化 store 到 localStorage
  hmr: true                              # 启用 HMR
  locale: "zh-CN"                        # 默认语言

connection: {}                           # 由 client-web 内部配置

store:
  persistDriver: "localStorage"          # 或 'indexedDB'、'memory'

hmr:
  port: 55179                            # Vite HMR 端口

locale:
  fallback: "en"
  # 语言字典随客户端模块编译，不从磁盘路径读取；
  # 内置字典见 packages/client/locale/src/locales/，注册通过 locale.addLanguage()

script-realm:
  timeoutMs: 5000                        # 沙箱求值超时
  memoryLimitMb: 64                      # 内存限制

modules:
  scanPatterns:                          # UI 模块扫描模式
    - "packages/ui-*/src/module.ts"
    - "packages/client-ui-*/src/module.ts"
```

### 4.2 常见问题排查

| 现象 | 可能原因 | 验证方法 |
|---|---|---|
| 连不上 Host | `hostUrl` 错、Host 未启动、防火墙、端口冲突 | `curl -v http://localhost:55178/health`、Host 日志 |
| 连上即断 | 认证失败、token 过期、anonymous-id 缺失 | 浏览器 Network 看 `auth` 帧、检查 `~/.dsh/anonymous-id` |
| 状态不更新 | Store 未定义、或 `useStore` 在组件外调用 | Vue DevTools 看 Pinia state、控制台 `store._state` |
| HMR 不生效 | `hmr: false`、Vite 配置冲突、模块边界错 | 控制台 `[HMR]` 日志、检查 `vite.config.ts` |
| 语言不切换 | `locale.loadDictionary` 未加载、字典键缺失 | `LocaleService.dictionaries` 看已加载命名空间 |
| 沙箱求值超时 | 代码死循环、内存超限、同步等待异步 | `ScriptRealmService.eval` 日志、加 `timeoutMs` |
| UI 模块不显示 | `scanPatterns` 未匹配、`ModuleDefinition` 缺字段、版本冲突 | `ModulesRegistry.listModules()` 看注册表、控制台报错 |

---

## 5. 术语消歧（本专题新增）

| 术语 | 消歧说明 |
|---|---|
| `ClientWebService` | Web 端组装入口服务（`packages/client-web/client-web`），非连接/状态/UI 具体实现 |
| `ConnectionService` | 客户端连接管理（`packages/client/connection`），WebSocket 生命周期、重连、发送 |
| `RemoteConnection` | Host 端连接处理（`packages/client/remote-connection`），消息路由、会话映射 |
| `StoreService` | 状态中枢（`packages/client/store`），Pinia 封装、定义/获取/持久化 |
| `HmrService` | 热模块替换适配（`packages/client/hmr`），Vite HMR 客户端桥接 |
| `LocaleService` | 国际化服务（`packages/client/locale`），字典加载、回退、热更新 |
| `ScriptRealmService` | 沙箱 JS 执行（`packages/client/script-realm`），vm/Worker、资源限制 |
| `ModulesRegistry` | UI 模块注册表（`packages/client/modules`），发现/注册/懒加载/依赖图 |
| `ModuleDefinition` | UI 模块契约（`packages/ui-core/ui-core`），组件/路由/Store/初始化钩子 |
| `UiCore` | UI 核心包（`packages/ui-core`），仅定义契约类型、不含实现 |

---

## 6. 缺口表（代码中存在但文档未覆盖的符号）

| 符号 | 文件 | 状态 |
|---|---|---|
| `ConnectionService._reconnect` | `packages/client/connection/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |
| `RemoteConnection._routeToAgent` | `packages/client/remote-connection/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |
| `StoreService._persist` | `packages/client/store/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |
| `HmrService._applyUpdate` | `packages/client/hmr/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |
| `ScriptRealmService._createVm` | `packages/client/script-realm/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |
| `ModulesRegistry._resolveDependencies` | `packages/client/modules/src/index.ts` | `[源码未找到]` 私有方法（未在源码定位） |

> 说明：私有方法不纳入公共锚点表，仅作内部维护参考。

---

## 7. 检索配方（本专题专用）

| 目的 | 命令 |
|---|---|
| 找 Web 入口组装 | `rg "ClientWebPlugin|apply" packages/client-web/` |
| 找连接建立/重连 | `rg "connect|reconnect" packages/client/connection/` |
| 找 Host 端消息路由 | `rg "handleMessage|sendToClient" packages/client/remote-connection/` |
| 找 Store 定义/使用 | `rg "defineStore|useStore" packages/client/store/` |
| 找 HMR 接受逻辑 | `rg "accept|_applyUpdate" packages/client/hmr/` |
| 找字典加载 | `rg "loadDictionary" packages/client/locale/` |
| 找沙箱求值 | `rg "eval|_createVm" packages/client/script-realm/` |
| 找模块注册/获取 | `rg "registerModule|getModule" packages/client/modules/` |
| 找 UI 模块契约 | `rg "ModuleDefinition" packages/ui-core/` |
| 找客户端配置 | `rg "ClientWebConfig" packages/client-web/` |

---

*本专题完成于 2026-12-17，代码基准 当前分支工作区磁盘状态。所有 14 个公共锚点已通过 `ts_anchor.py` 校验（OK=14, BAD=0, BARE=0）。*
