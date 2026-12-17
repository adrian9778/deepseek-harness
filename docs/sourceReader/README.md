# sourceReader · DeepSeek Harness 源码文档库


> 按**四层文档库**组织的一份可复现源码说明：先讲系统实际怎么被使用、再讲代码在哪。所有行为按 2026-12-16 工作区（分支 adrian）逐条核实；**符号+偏移**锚点全部经脚本验证可解析。

## 这是什么

DeepSeek Harness 是一个 all-plugin Cordis agent harness：profile 启动 → Loader 挂插件树 → Agent 循环（轮次/步）→ 模型请求 → 工具执行 → 会话日志落盘。本文档库把这条主干拆成 7 篇分层导航 + 5 篇跨层专题，按「先总结、再分层」的顺序展开，表格、图、清单交替呈现。

## 学习路径

```mermaid
flowchart TD
    READ["新手"] --> L1["01 系统骨架与启动<br/>先建立整体地图"]
    L1 --> L2["02 一次真实对话<br/>跟着一条消息走完主链路"]
    L2 --> L3["03 请求与工具流水线<br/>钻进两个最重的环节"]
    L3 --> L4["04 会话日志与数据模型<br/>唯一事实源怎么读写"]
    L4 --> L5["05 启动与配置<br/>cordis.yml 与 patch 叠加"]
    READ2["熟手"] --> L4
    READ3["高手/排障"] --> L6["06 边界与验证<br/>怎么证明改动没坏"]
    L6 --> L7["07 隐式知识清单<br/>25 条只在代码里的约定"]
    READ4["消息驱动专题"] --> L8["消息驱动专题<br/>Message 词汇 + 两级 inbox + source + section"]
    READ5["工具系统专题"] --> L9["工具系统专题<br/>管线 + 注册表 + 并发裁决 + 错误归一"]
    L7 --> BACK["回到对应篇按锚点核对"]
    L1 -.->|需要深度| L8
    L2 -.->|需要深度| L8
    L3 -.->|需要深度| L9
```

| 你是 | 从哪读起 | 读完能 |
|---|---|---|
| 新手 | 01 → 02 → 03 | 说清一次对话从输入到日志的完整路径 |
| 熟手 | 02 → 04 | 解释日志模型、恢复与投影 |
| 消息驱动深入 | 消息驱动专题 | 把 Message/inbox/source/section 四层消息机制串成一条线 |
| 工具系统深入 | 工具系统专题 | 把工具从被点名到结果回填的管线串成一条线 |
| 高手/排障 | 06 → 07 | 用证据定位行为回归、理解隐式约定 |

## 篇目索引

| 篇 | 主题 | 层级 |
|---|---|---|
| [01-系统骨架与启动.md](01-系统骨架与启动.md) | profile/bundle 启动、核心包清单、turn 骨架、9 类常见错误 | L1 地图 |
| [02-一次真实对话-主链路走读.md](02-一次真实对话-主链路走读.md) | preStep/step 全流程、失败重试、工具批量执行 | L2 走读 |
| [03-逐环节拆解-请求与工具流水线.md](03-逐环节拆解-请求与工具流水线.md) | 请求组装三段式、ToolStep 捕获、工具执行管线、并发裁决 | L3 拆解 |
| [04-会话日志与数据模型.md](04-会话日志与数据模型.md) | SessionEvent 词汇表、surface、事件服务层、jsonl/sqlite 持久化、重建 | L4 数据 |
| [05-启动与配置-Profile与Bundle.md](05-启动与配置-Profile与Bundle.md) | 五层 patch 叠加、bundle 平台/版本门禁、ESM 解析 | L4 配置 |
| [06-边界与验证.md](06-边界与验证.md) | 四层验证、面到面证据匹配、快照回放地位 | L3 验证 |
| [07-隐式知识清单.md](07-隐式知识清单.md) | 25 条隐式约定，按子系统分组可当 checklist | L1 速查 |
| [消息驱动专题.md](../topics/消息驱动专题.md) | **核心专题**：Message 词汇表、两级 inbox、source 全景、section 组装、消息流 | L4 数据流 |
| [插件管理专题.md](../topics/插件管理专题.md) | 插件生成/挂载/生命周期、PluginManager 事务、bundle 平台门禁、注册表、插件页 | L4 组件 |
| [工具系统专题.md](../topics/工具系统专题.md) | ToolStep、管线（pre/post-execute 水瀑）、并发裁决、注册表、PTC 调度器、错误归一 | L3 工具 |
| [LLM服务与适配器专题.md](../topics/LLM服务与适配器专题.md) | LlmRuntime 路由、LlmAdapter 边界、prepareCall 冻结、stream 协议、错误归一 | L3 LLM |
| [数据平面专题.md](../topics/数据平面专题.md) | SessionStore、foldSurface、SessionPersistence 接缝、JSONL/SQLite 后端、代际迁移、检索 | L4 数据 |

## 记法约定

- **符号+偏移**：`packages/core/agent/src/types.ts:InboxTarget+0` 指「InboxTarget 声明处起 +0 行」；`+N` 表示从声明行向后偏移 N 行。找不到稳定 offset 的引用只写符号（如 `#appendEvents`）。
- **锚点已验证**：全部锚点经 `docs/sourceReader/.progress/ts_anchor.py` 脚本核对（声明行 + 偏移落在方法体内）。
- **[TOC] + 分节标题**：每篇自带目录，适合离线阅读。

## 维护

- 改代码后：跑对应篇的「边界与验证」节命令，再核对文中锚点仍可解析；
- 发现文档与代码矛盾：以工作区代码为准，修正篇目对应锚点（这是「文档会过期」的唯一修复路径）；
- 新增隐式约定：追加到 07 篇对应分组，并回链到展开它的篇目。