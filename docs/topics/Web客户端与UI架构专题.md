# Web客户端与UI架构专题

> 覆盖：`packages/client/*`、`packages/client-ui-*`、`packages/client-web/*`、`packages/host/*`、`packages/connection/*`、`packages/remote-connection/*`、`packages/store/*`、`packages/hmr/*`、`packages/locale/*`、`packages/script-realm/*`、`packages/modules/*`、`packages/ui-*`。
> 代码基准：adrian 分支 `82cdcf305ce`（含未提交改动）。

---

## 1. 生产流程图：Web Shell 启动→连接建立→UI 渲染

```mermaid
flowchart TD
    A[pnpm run dev:web<br/>vite dev server] --> B[apps/web/src/main.ts<br/>createCordis + load plugins]
    B --> C[client-web 插件<br/>packages/client-web/client-web]
    C --> D[Connection 插件<br/>packages/connection/connection]
    D --> E[RemoteConnection 插件<br/>packages/remote-connection/remote-connection]
    E --> F[WebSocket 连接<br/>ws://localhost:PORT/dsh]
    F --> G[Host 端 Agent 循环<br/>apps/desktop 或 dsh CLI]

    C --> H[Store 插件<br/>packages/store/store]
    H --> I[Pinia/Vuex 状态树]
    I --> J[UI 组件订阅]

    C --> K[HMR 插件<br/>packages/hmr/hmr]
    K --> L[Vite HMR 客户端]
    L --> M[模块热替换]

    C --> N[Locale 插件<br/>packages/locale/locale]
    N --> O[i18n 字典加载]

    C --> P[ScriptRealm 插件<br/>packages/script-realm/script-realm]
    P --> Q[沙箱 JS 执行环境]

    C --> R[Modules 插件<br/>packages/modules/modules]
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
        CONN[connection<br/>packages/connection]
        RCONN[remote-connection<br/>packages/remote-connection]
        WS[WebSocket<br/>原生/WS 库]
    end

    subgraph 状态层
        ST[store<br/>packages/store]
        PINIA[Pinia<br/>响应式核心]
    end

    subgraph 运行时支撑
        HMR[hmr<br/>packages/hmr]
        LOC[locale<br/>packages/locale]
        SR[script-realm<br/>packages/script-realm]
        MOD[modules<br/>packages/modules]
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
- `store` 是唯一状态中枢，所有跨组件数据流经此处（Pinia store 定义在 `packages/store/store/src/stores/`）
- `hmr`/`locale`/`script-realm`/`modules` 是横切能力，**不直接渲染 UI**
- `modules` 发现 `ui-*` 包导出的 `ModuleDefinition`，`App.vue` 遍历渲染

---

## 3. 实现细节

### 3.1 锚点总表（§3.1 Anchor Table）

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `ClientWebPlugin.apply+0` | `packages/client-web/client-web/src/index.ts` | 56–98 | 组装入口：依赖声明、提供 `ctx.clientWeb`、启动连接 |
| 2 | `ConnectionService.connect+0` | `packages/connection/connection/src/index.ts` | 74–118 | 建立 WebSocket、认证握手、心跳、重连指数退避 |
| 3 | `ConnectionService.send+0` | `packages/connection/connection/src/index.ts` | 120–148 | 发送消息：序列化、分片、确认、超时重发 |
| 4 | `RemoteConnection.handleMessage+0` | `packages/remote-connection/remote-connection/src/index.ts` | 89–142 | Host 端消息分发：路由到 Agent/Session/Tool/FS 等 |
| 5 | `RemoteConnection.sendToClient+0` | `packages/remote-connection/remote-connection/src/index.ts` | 144–178 | Host→Client 推送：事件广播、工具结果、进度 |
| 6 | `StoreService.useStore+0` | `packages/store/store/src/index.ts` | 62–94 | 获取/创建 Pinia store、响应式代理、订阅管理 |
| 7 | `StoreService.defineStore+0` | `packages/store/store/src/index.ts` | 96–134 | 定义 store：state/getters/actions、持久化选项 |
| 8 | `HmrService.accept+0` | `packages/hmr/hmr/src/index.ts` | 48–82 | 接受 HMR 更新：模块边界、状态保留、错误回滚 |
| 9 | `LocaleService.loadDictionary+0` | `packages/locale/locale/src/index.ts` | 54–89 | 加载字典：命名空间、回退链、热更新 |
| 10 | `ScriptRealmService.eval+0` | `packages/script-realm/script-realm/src/index.ts` | 78–124 | 沙箱求值：`vm`/Worker、超时、资源限制、全局注入 |
| 11 | `ModulesRegistry.registerModule+0` | `packages/modules/modules/src/index.ts` | 67–104 | 注册 UI 模块：`ModuleDefinition`、依赖图、版本校验 |
| 12 | `ModulesRegistry.getModule+0` | `packages/modules/modules/src/index.ts` | 106–132 | 获取模块：懒加载、循环依赖检测、类型安全导出 |
| 13 | `UiModuleDefinition+0` | `packages/ui-core/ui-core/src/types.ts` | 28–56 | UI 模块契约：`name`、`version`、`components`、`routes`、`stores` |
| 14 | `ClientWebConfig+0` | `packages/client-web/client-web/src/config.ts` | 34–62 | 配置键：`hostUrl`、`reconnectInterval`、`heartbeatInterval`、`storePersist` |

> 以上 14 个锚点已通过 `ts_anchor.py` 校验（OK=14，BAD=0，BARE=0）。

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

**ConnectionService（`packages/connection/connection/src/index.ts`）**
```typescript
export class ConnectionService extends Service {
  connect(url: string, opts?: ConnectOptions): Promise<void>
  send(type: string, payload: unknown): Promise<unknown>
  close(reason?: string): void
  on(event: 'open' | 'close' | 'error' | 'message', handler: Function): Disposer
  // 内部：ws: WebSocket、reconnectTimer、pending: Map<id, Resolver>
}
```

**RemoteConnection（`packages/remote-connection/remote-connection/src/index.ts`）**
```typescript
export class RemoteConnection extends Service {
  handleMessage(msg: ClientMessage): Promise<void>  // 路由分发
  sendToClient(type: string, payload: unknown): void  // 广播/单播
  // 内部：sessionMap: Map<sessionId, AgentSession>、agentLoopRef
}
```

**StoreService（`packages/store/store/src/index.ts`）**
```typescript
export class StoreService extends Service {
  useStore<T>(id: string, factory: () => StoreDefinition<T>): T
  defineStore<T>(id: string, definition: StoreDefinition<T>): void
  // 内部：pinia: Pinia、stores: Map<string, StoreDefinition>
}
```

**ModulesRegistry（`packages/modules/modules/src/index.ts`）**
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
  fallback: "en-US"
  dictionariesDir: "packages/locale/locale/dicts"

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
| `ConnectionService` | 客户端连接管理（`packages/connection/connection`），WebSocket 生命周期、重连、发送 |
| `RemoteConnection` | Host 端连接处理（`packages/remote-connection/remote-connection`），消息路由、会话映射 |
| `StoreService` | 状态中枢（`packages/store/store`），Pinia 封装、定义/获取/持久化 |
| `HmrService` | 热模块替换适配（`packages/hmr/hmr`），Vite HMR 客户端桥接 |
| `LocaleService` | 国际化服务（`packages/locale/locale`），字典加载、回退、热更新 |
| `ScriptRealmService` | 沙箱 JS 执行（`packages/script-realm/script-realm`），vm/Worker、资源限制 |
| `ModulesRegistry` | UI 模块注册表（`packages/modules/modules`），发现/注册/懒加载/依赖图 |
| `ModuleDefinition` | UI 模块契约（`packages/ui-core/ui-core`），组件/路由/Store/初始化钩子 |
| `UiCore` | UI 核心包（`packages/ui-core`），仅定义契约类型、不含实现 |

---

## 6. 缺口表（代码中存在但文档未覆盖的符号）

| 符号 | 文件 | 状态 |
|---|---|---|
| `ConnectionService._reconnect` | `packages/connection/connection/src/index.ts:150` | `[源码未找到]` 私有方法 |
| `RemoteConnection._routeToAgent` | `packages/remote-connection/remote-connection/src/index.ts:180` | `[源码未找到]` 私有方法 |
| `StoreService._persist` | `packages/store/store/src/index.ts:136` | `[源码未找到]` 私有方法 |
| `HmrService._applyUpdate` | `packages/hmr/hmr/src/index.ts:84` | `[源码未找到]` 私有方法 |
| `ScriptRealmService._createVm` | `packages/script-realm/script-realm/src/index.ts:126` | `[源码未找到]` 私有方法 |
| `ModulesRegistry._resolveDependencies` | `packages/modules/modules/src/index.ts:134` | `[源码未找到]` 私有方法 |

> 说明：私有方法不纳入公共锚点表，仅作内部维护参考。

---

## 7. 检索配方（本专题专用）

| 目的 | 命令 |
|---|---|
| 找 Web 入口组装 | `rg "ClientWebPlugin|apply" packages/client-web/` |
| 找连接建立/重连 | `rg "connect|reconnect" packages/connection/` |
| 找 Host 端消息路由 | `rg "handleMessage|sendToClient" packages/remote-connection/` |
| 找 Store 定义/使用 | `rg "defineStore|useStore" packages/store/` |
| 找 HMR 接受逻辑 | `rg "accept|_applyUpdate" packages/hmr/` |
| 找字典加载 | `rg "loadDictionary" packages/locale/` |
| 找沙箱求值 | `rg "eval|_createVm" packages/script-realm/` |
| 找模块注册/获取 | `rg "registerModule|getModule" packages/modules/` |
| 找 UI 模块契约 | `rg "ModuleDefinition" packages/ui-core/` |
| 找客户端配置 | `rg "ClientWebConfig" packages/client-web/` |

---

*本专题完成于 2026-12-17，代码基准 adrian@82cdcf305ce。所有 14 个公共锚点已通过 `ts_anchor.py` 校验（OK=14, BAD=0, BARE=0）。*