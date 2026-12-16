[TOC]

# 05 · 启动与配置：Profile、Bundle 与 cordis.yml 的组装机制

[English](05-启动与配置-Profile与Bundle.md) | 中文

> 层级 4（配置层）：01 篇讲了「profile 怎么被拉起来」，本篇钻进配置的**真身**——一个插件树不是一份 cordis.yml，而是多个 patch 层按固定顺序叠加的结果。理解这层叠加，才懂「为什么改了 cordis.yml 没生效」「为什么 bundle 里的改动被用户补丁盖住」。

## 1. 先总结

配置体系 = **Profile 目录（cordis.yml + patches）+ Bundle（安装的插件集合）+ 命令行 patch 层**。启动时 `loadProfileDirectory` 扫描 Bundle、校验平台与兼容性、读出按序叠加的 patch 列表；`composeProfile` 把叠加结果与 bundle 树合并成最终插件配置，再交给 Loader 挂载。**叠加顺序固定且可预测：先 bundle，后用户，最后命令行/overlay**——后写者赢。

## 2. 配置分层总览

```mermaid
flowchart TD
    subgraph layers["patch 叠加顺序 (readProfilePatches)"]
        L1["① Bundle patches<br/>readBundlePatches"]
        L2["② profile patch 文件<br/>patchPath"]
        L3["③ home patch 文件<br/>PROFILE_PATCH_FILENAME"]
        L4["④ overlayPaths<br/>loadOverlayPatches"]
        L5["⑤ telemetry patch<br/>按环境解析"]
    end
    L1 --> L2 --> L3 --> L4 --> L5
    L5 --> COMPOSE["composeProfile<br/>合并成 Profile"]
    COMPOSE --> MOUNT["Loader 挂载插件树"]
```

`readProfilePatches`（`packages/boot/app-boot/src/profile-context.ts:readProfilePatches+0`）就是这五层的实现：**structuredClone 深拷贝后按序拼接**（补丁互相隔离，先复制再合并——不会出现某层 mutate 另一层）。任何一层文件缺失/不可读/不是 patch 列表都**直接抛错**——misconfiguration fails loud，不静默跳过。

## 3. Bundle：插件的分发单元

Bundle 是「一组插件的安装单元」，由 `loadProfileDirectory`（`packages/boot/app-boot/src/profile.ts:loadProfileDirectory+0`）在一连串步骤里处理：

1. **解析 Bundle 目录**：`resolveBundleDir` 从锚点定位安装位置；
2. **平台断言**：`assertBundlePlatform`（`packages/boot/app-boot/src/bundle-platform.ts:assertBundlePlatform+0`）——bundle 声明的平台与当前不匹配时拒绝；
3. **兼容性评估**：`evaluatePluginCompatibility` / `pluginCompatibilityWarning`——装的 bundle 与 DSH 版本不兼容时给出警告或拒绝；
4. **退役 bundle 剔除**：`dropRetiredBundles`——已退役的 bundle 不再进树；
5. **版本豁免**：`readProfileVersionExemptions`——显式豁免的插件跳过版本门禁。

Bundle 自身的 patch 通过 `readBundlePatches`（`profile-context.ts:readBundlePatches+0`）读出，作为叠加层的第一层——**bundle 的默认配置先于用户配置应用**，之后用户的 patch 层可以覆盖。

## 4. cordis.yml 与 patch 语义

cordis.yml 定义 profile 的**静态骨架**（哪些插件、初始顺序）；patch 层做**增量修正**（改配置、增删插件、禁用条目）。两者的解析规则：

- `!!js` 表达式只在 plugin `config` 与 entry `disabled` 下求值，其余元数据保持字面量——条件组合改用 **overlay**（`--patch` 参数挂 overlay 文件）；
- Raw/Web 模式的 bare 插件必须出现在其 resolver manifest 的 `dependencies` 里（`verify-cordis-config` 强制）；
- 禁用插件不删条目，`disabled: true` 保留可恢复态——重载 HMR 时能区分「没挂」与「被禁用」。

## 5. ESM 解析：插件树怎么被找到

插件导入走 `ResolutionRouter`（`packages/boot/app-boot/src/profile-resolution/resolver.ts:EsmResolve+0` 一带）。它拦截 bare 导入：命中的交路由规则处理，未命中的交给 Node 原生解析，并保持「错误指向真实 importer」的语义（`throwWithImporter`）——**插件的 import 失败报错指向使用者文件，而不是 loader 内部**，这是排障友好的设计落点。

## 6. 改动怎么生效

| 改动 | 生效路径 | 注意 |
|---|---|---|
| cordis.yml 的 patch 层 | 重启 profile（Loader 树重挂） | 改静态骨架必须重启 |
| 禁用某插件 | patch 设 `disabled: true` | 保留条目，可恢复 |
| 插件 config | patch 或 cordis.yml | config 改动若在运行时注册需看插件自己是否支持热更新 |
| bundle 升级 | bundle install 后重启 | 兼容性评估决定放行还是警告 |
| 平台不匹配 | `assertBundlePlatform` 直接拒绝 | 不是 warn——平台不变量是硬的 |

## 7. 常见错误预期

| 现象 | 真实原因 | 怎么确认 |
|---|---|---|
| 改了 cordis.yml 没生效 | 静态骨架只在启动时读 | 重启 profile |
| 用户 patch 盖住了 bundle 默认 | 叠加顺序固定：bundle 在前 | 查 `readProfilePatches` 顺序 |
| 插件 import 报错指错文件 | 未干预的导入保持原 importer 语义 | 看 ResolutionRouter 的 restoreImporter |
| bundle 装不上 | 平台断言或版本兼容拒绝 | `assertBundlePlatform` / `evaluatePluginCompatibility` 日志 |
| `--patch` overlay 不生效 | overlay 必须是 patch 列表，否则抛错 | `loadOverlayPatches` 校验 |

## 8. 隐式知识：读这段代码必须知道的

1. **叠加顺序是协议，不是实现细节**：bundle → profile → home → overlay → telemetry，任何依赖「某层先赢」的调试思路都先对照这个顺序。
2. **patch 是深拷贝后再合并**：读配置时不会互相污染；写补丁文件时也不需要担心加载顺序副作用。
3. **禁用 ≠ 删除**：disabled 条目留在树里，重载时保持身份——这是 HMR 安全的基石。
4. **misconfiguration fails loud**：缺文件、坏格式、平台不匹配全部拒绝启动；「配置错但能跑」在这套体系里不存在。
5. **`!!js` 的作用域极窄**：只有 config 与 disabled 两处可求值，扩作用域会引发注入面问题，别当成通用模板引擎。

## 9. 文件索引（本篇引用过的地方）

- `packages/boot/app-boot/src/profile-context.ts:readProfilePatches+0` — 五层 patch 叠加
- `packages/boot/app-boot/src/profile-context.ts:readBundlePatches+0` — bundle patch 读取
- `packages/boot/app-boot/src/profile.ts:loadProfileDirectory+0` — bundle 扫描/平台断言/兼容性总入口
- `packages/boot/app-boot/src/bundle-platform.ts:assertBundlePlatform+0` — 平台断言
- `apps/cli/src/profile-boot.ts:runProfile+0` — profile 启动总入口（01 篇已锚）
- `apps/cli/src/profile-boot.ts:composeProfile+0` — 叠加结果合并（01 篇已锚）
- `packages/boot/app-boot/src/profile-resolution/resolver.ts:EsmResolve+0` — 插件导入解析
- 交叉引用：01 篇的「配置段」、06 篇的「验证方式」