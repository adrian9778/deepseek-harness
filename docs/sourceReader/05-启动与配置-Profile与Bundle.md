# 05 启动与配置：Profile 与 Bundle

> **代码基准**：`当前分支工作区磁盘状态`（工作区含未提交文档改动）；核实日期 2026-12-18；范围：profile 目录结构、bundle 分层、补丁合并顺序。不含启动主流程本身（见 01）。

---

## 0. 结论速览

**一句话**：profile 是一份「哪些 bundle 按什么顺序叠、再叠用户自己的补丁」的清单；每个 bundle 贡献一份 `cordis.patch.yml`，按层序合成最终配置树，后写的层覆盖先写的层。

| 问题 | 结论 | 证据 |
|---|---|---|
| profile 根文件叫什么 | `cordis.yml` | `apps/cli/src/profile-boot.ts:PROFILE_ROOT_FILENAME+0` |
| bundle 怎么贡献配置 | 每个 bundle 的 `cordis.patch.yml` | `packages/bundle/base/cordis.patch.yml` |
| 层序是什么 | `dsh.profile.bundles` 顺序 → 启动器 `--patch` 文件 → 用户自己的 `cordis.patch.yml` | `packages/boot/app-boot/src/profile.ts:loadProfile+0` |
| 同名行谁赢 | 后写的层覆盖前面的层，按行 id 匹配 | `packages/bundle/base/cordis.patch.yml` 文件头注释 |
| 配置项是合并还是替换 | 补丁**替换**该行的整个 `config`，不合并 | 同上 |
| 有几种 bundle | 7 个：`base`、`headless`、`web-app`、`acp-app`、`sdk-app`、`sdk-minimal`、`sdk-preset` | `packages/bundle/` 目录 |
| 某层解析不到怎么办 | 跳过并写 stderr，不中止启动 | `packages/boot/app-boot/src/profile.ts:loadProfile+0` |

**适用范围**：所有 `dsh --profile <name>` 启动。**不做什么**：不列某个具体 profile 的完整插件清单（取决于用户 `$DSH_HOME`）。

---

## 1. 生产视角：profile 如何变成配置树

### 1.1 参与者与真实入口

| 参与者 | 是谁 | 做什么 |
|---|---|---|
| profile | `$DSH_HOME/profiles/<name>/` | 提供 bundle 清单与用户补丁 |
| bundle 包 | `@deepseek-ai/dsh-<mode>` | 提供 `cordis.patch.yml` |
| `loadProfile` | `packages/boot/app-boot/src/profile.ts` | 按层读入并合成 |
| `prepareProfilePatches` | `packages/boot/app-boot/src/index.ts` | 把补丁转成 Loader 可用的形态 |
| Loader | `vendor/cordis-plugin-loader` | 按最终配置树激活插件 |

前置条件：

- profile 目录存在且含 `cordis.yml`（缺失时 `prepareProfile` 会从默认 profile 初始化）。
- 每个 bundle 包可解析到（工作区依赖或已安装）。

### 1.2 生产主流程图

```mermaid
flowchart TD
    A["dsh --profile <name>"] --> B["读 profiles/&lt;name&gt;/cordis.yml"]
    B --> C["按 dsh.profile.bundles 顺序列 bundle"]
    C --> D["逐个读 bundle 的 cordis.patch.yml"]
    D --> E{"包可解析?"}
    E -- 否 --> F["写 stderr 提示并跳过"]
    E -- 是 --> G["加入层列表"]
    F --> H
    G --> H["追加启动器 --patch 层"]
    H --> I["追加用户 profiles/&lt;name&gt;/cordis.patch.yml"]
    I --> J["prepareProfilePatches 合成"]
    J --> K["mountRootInclude 挂载"]
    K --> L["Loader 按服务可用性激活"]
```

图注：

- **E 是软失败**：单个 bundle 解析不到不会中止启动，只写 stderr 后跳过——这是为了让缺依赖的 profile 仍能起来。
- **H 与 I 的顺序固定**：启动器层在用户层之前，所以用户层能覆盖启动器层。
- **L 不看行序**：`cordis.patch.yml` 文件头明确写「Row order carries no load semantics」，激活由服务可用性驱动。

### 1.3 输入、处理环节、输出

| 环节 | 输入 | 处理 | 输出 |
|---|---|---|---|
| profile 读取 | profile 名 | 定位目录、读 `cordis.yml` | bundle 清单 |
| bundle 读取 | 每个 bundle 包 | 读 `cordis.patch.yml` | 一层补丁 |
| 补丁合成 | 多层补丁 | 按 id 逐层覆盖 | 最终补丁列表 |
| 配置树挂载 | 合成结果 | `mountRootInclude` | Loader 可见的树 |
| 激活 | 配置树 | 按 `inject` 拓扑 | 运行中的服务图 |

### 1.4 业务分支、异常表现与边界

| 情况 | 用户看到什么 | 代码行为 |
|---|---|---|
| profile 目录不存在 | 自动初始化，正常启动 | `prepareProfile` 复制默认 profile |
| 某 bundle 包缺失 | stderr 一行 `skipping profile bundle "<name>": <reason>` | 跳过该层 |
| 两个 bundle 配同一 id | 后层赢 | 按 id 覆盖 |
| 用户补丁想改某行 | 直接写 `cordis.patch.yml` | 用户层最后应用 |
| 某行 `disabled: !!js ...` | 条件成立才挂载 | 运行时求值 |

**「无此分支」说明**：配置层**没有**「部分合并 config」的语义——补丁替换整行 `config`，查证范围为 `base/cordis.patch.yml` 文件头注释。

### 1.5 一次真实启动的层序示例

```
dsh --profile headless "任务"
```

1. `cordis.yml` 列出 `dsh.profile.bundles`：假设为 `["base", "headless"]`。
2. 读 `packages/bundle/base/cordis.patch.yml`：注册 `llm`、`session`、`session-log-deepseek` 等基础行。
3. 读 `packages/bundle/headless/cordis.patch.yml`：
   - 改 `system-prompt` 的 `personaPrefix`；
   - 把 `agent-preset-registry` 从 disabled 改为启用；
   - 插入 `headless-startup` 与 `headless-runner` 两行。
4. 读用户自己的 `profiles/headless/cordis.patch.yml`（若有）。
5. `prepareProfilePatches` 合成，`mountRootInclude` 挂载，Loader 激活。
6. 用户看到 `headless-runner` 开始消费任务文本。

---

## 2. 开发视角：代码怎样实现

### 2.1 实现地图

| 层次 | 文件 | 符号 | 职责 |
|---|---|---|---|
| profile 常量 | `apps/cli/src/profile-boot.ts` | `PROFILE_ROOT_FILENAME+0` | 定义 `cordis.yml` |
| profile 初始化 | `apps/cli/src/profile-boot.ts` | `prepareProfile+0` | 缺失时从默认复制 |
| profile 加载 | `packages/boot/app-boot/src/profile.ts` | `loadProfile+0` | 按层合成 |
| 补丁转换 | `packages/boot/app-boot/src/index.ts` | `prepareProfilePatches` | 转成 Loader 形态 |
| base bundle | `packages/bundle/base/cordis.patch.yml` | — | 共享核心行 |
| headless bundle | `packages/bundle/headless/cordis.patch.yml` | — | 一次性任务模式 |

### 2.2 技术前置条件

- **层序是语义**：`dsh.profile.bundles` 的数组顺序决定覆盖优先级。
- **按 id 匹配**：补丁不是按文件位置，而是按行的 `id`。
- **`config` 整体替换**：不能靠补丁做「只改一个字段」。

### 2.3 真实调用链

| 调用方 | 关系 | 被调用方 | 触发与输入 | 返回与后续 | 错误与副作用 |
|---|---|---|---|---|---|
| `runProfile` | 调用 | `loadProfile` | profile 名与上下文 | 合成后的 profile | 缺失 bundle 跳过并写 stderr |
| `loadProfile` | 读 | 各 bundle 的 `cordis.patch.yml` | 包名 | 一层补丁 | 包解析失败跳过 |
| `runProfile` | 调用 | `boot` | 合成结果作为补丁 | `Context` | 见 01 |
| `boot` | 调用 | `mountRootInclude` | 补丁列表 | 挂载结果 | 见 01 |

### 2.4 开发实现图

```mermaid
flowchart LR
    subgraph CLI["apps/cli"]
        PB["profile-boot.ts: runProfile+0"]
        PP["profile-boot.ts: prepareProfile+0"]
        FN["profile-boot.ts: PROFILE_ROOT_FILENAME+0"]
    end
    subgraph BOOT["packages/boot/app-boot"]
        LP["profile.ts: loadProfile+0"]
        PPP["index.ts: prepareProfilePatches"]
        MRI["index.ts: mountRootInclude+0"]
    end
    subgraph BUNDLES["packages/bundle"]
        B["base/cordis.patch.yml"]
        H["headless/cordis.patch.yml"]
        W["web-app/cordis.patch.yml"]
    end
    PB --> PP
    PB --> LP
    LP --> B
    LP --> H
    LP --> W
    PB --> PPP
    PPP --> MRI
```

图注：

- `loadProfile` 是唯一读 bundle 补丁的地方。
- `prepareProfilePatches` 与 `mountRootInclude` 都在 `boot` 之前或之中，属于「把补丁交给 Loader」的两步。
- `PROFILE_ROOT_FILENAME` 只是常量，改动它等于改所有 profile 的目录约定。

### 2.5 关键分支与失败处理

```mermaid
flowchart TD
    A["profile 目录"] --> B{"cordis.yml 存在?"}
    B -- 否 --> C["prepareProfile 从默认复制"]
    B -- 是 --> D["读 bundles 清单"]
    C --> D
    D --> E{"逐个 bundle 可解析?"}
    E -- 否 --> F["stderr 提示并跳过该层"]
    E -- 是 --> G["加入层列表"]
    F --> H["继续下一层"]
    G --> H
    H --> I{"还有层?"}
    I -- 是 --> E
    I -- 否 --> J["合成 + 挂载"]
```

**软失败的价值**：跳过而非中止，让「装了新 bundle 但没装它的依赖」不会把整个 profile 打死；代价是配置可能不完整，只能从 stderr 发现。

### 2.6 函数级细节：从命令行到插件树的六个函数

启动配置这条链路由六个函数串成，每个只负责一段。改配置行为时先在这里定位。

| 函数 | 锚点 | 输入 → 输出 | 关键行为 |
|---|---|---|---|
| `runCli` | `apps/cli/src/bin.ts:runCli+0` | 进程参数 → 无 | CLI 总入口，解析后转给 `runProfile` |
| `runProfile` | `apps/cli/src/profile-boot.ts:runProfile+0` | profile 名 + 选项 → `{ ctx, shutdown }` | 解析 profile 目录、装代理（`installProxyFromEnvironment`）、调 `boot`、注册关停 |
| `resolveConfigPath` | `packages/boot/app-boot/src/index.ts:resolveConfigPath+0` | 相对路径 → 绝对路径 | `replay` 快照模式把 `cordis.yml` 换成 `cordis.snapshot.yml` |
| `loadOptionalPatches` | `packages/boot/app-boot/src/index.ts:loadOptionalPatches+0` | 文件路径 → `PatchOptions[] \| undefined` | 只吞 `ENOENT` |
| `loadOverlayPatches` | `packages/boot/app-boot/src/index.ts:loadOverlayPatches+0` | 文件路径 → `PatchOptions[]` | 缺失直接抛，因为文件被点名 |
| `prepareProfilePatches` | `packages/boot/app-boot/src/compatibility-preflight.ts:prepareProfilePatches+0` | 补丁列表 → Loader 形态 | **必须在根 `include` 导入任何插件之前**完成 |

`PROFILE_ROOT_FILENAME`（`apps/cli/src/profile-boot.ts:PROFILE_ROOT_FILENAME+0`）是常量 `'cordis.yml'`——profile 根文件名只在这里定义，其它地方一律引用它，不要写字面量。

诊断用的 `renderConfigDump`（`packages/boot/app-boot/src/index.ts:renderConfigDump+0`）值得一提：它把「基础配置 + 各层补丁」合成一份带来源注释的 YAML。它的合成算法与 `boot()` 用的是**同一个** `applyEntryPatches`，所以 dump 出来看到的就是启动时真正生效的配置——这是排障时最可靠的一份证据，比读多份补丁文件自己脑补叠加结果要准。

### 2.7 必须保持的规则

1. **层序即优先级**：不要重排 `dsh.profile.bundles` 数组。
2. **按 id 定位行**：新增补丁必须引用已存在的行 id 或显式 `insert`。
3. **`config` 整体替换**：需要合并语义时必须在插件内部实现。
4. **行序无语义**：不要依赖 `cordis.patch.yml` 里的书写顺序。
5. **跳过要留痕**：任何跳过必须写 stderr，不能静默。

---

## 3. 验证、缺口与后续修改

### 3.1 代码回核记录

| 结论 | 锚点 | 状态 |
|---|---|---|
| profile 根文件是 `cordis.yml` | `apps/cli/src/profile-boot.ts:PROFILE_ROOT_FILENAME+0` | 已回核 |
| 7 个 bundle | `packages/bundle/` 目录 | 已回核 |
| 补丁按层覆盖 | `packages/bundle/base/cordis.patch.yml` 文件头 | 已回核 |
| 缺失 bundle 跳过 | `packages/boot/app-boot/src/profile.ts:loadProfile+0` | 已回核 |
| 行序无语义 | `packages/bundle/base/cordis.patch.yml` 文件头 | 已回核 |

### 3.2 已知缺口

| 缺口 | 原因 | 影响 |
|---|---|---|
| 各 bundle 的完整行清单 | 取决于 profile，且会随版本变化 | 本文只给机制，不抄行清单 |
| `skippedBundles` 的判定细节 | 未读 `profile.ts` 全部 | 跳过原因分类待补 |

### 3.3 修改联动清单

动这块前必查：

1. `packages/bundle/base/cordis.patch.yml` — 新增基础行会影响所有 base-backed profile。
2. `packages/bundle/<mode>/cordis.patch.yml` — 模式专属行不应写进 base。
3. `packages/boot/app-boot/src/profile.ts:loadProfile+0` — 层序改动会静默改变所有 profile 行为。
4. `docs/AGENTS.md` 与 `docs/architecture.md` — 启动与配置属该文档范围。

---

*生成时间：2026-12-18 | 代码基准：当前分支工作区磁盘状态 | 完整模式 v2.0（全库实测重写）*
