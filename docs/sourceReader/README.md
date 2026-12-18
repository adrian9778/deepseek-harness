# sourceReader · DeepSeek Harness 源码文档库

> 按**四层文档库**组织的一份可复现源码说明：先讲系统实际怎么被使用、再讲代码在哪。所有行为按当前工作区（分支 `adrian`，含未提交改动）逐条核实；**符号+偏移**锚点全部经 `ts_sweep.py` 校验可解析。

## 这是什么

DeepSeek Harness 是一个 all-plugin Cordis agent harness：profile 启动 → Loader 挂插件树 → Agent 循环（轮次/步）→ 模型请求 → 工具执行 → 会话日志落盘。本文档库把这条主干拆成 7 篇分层导航 + 23 篇跨层专题，按「先总结、再分层」的顺序展开，表格、图、清单交替呈现。

## 学习路径

```mermaid
flowchart TD
    READ["新手"] --> L1["01 系统骨架与启动<br/>先建立整体地图"]
    L1 --> L2["02 一次真实对话<br/>跟着一条消息走完主链路"]
    L2 --> L3["03 请求与工具流水线<br/>钻进两个最重的环节"]
    L3 --> L4["04 会话日志与数据模型<br/>唯一事实源怎么读写"]
    L4 --> L5["05 启动与配置<br/>cordis.yml 与 bundle 叠加"]
    READ2["熟手"] --> L4
    READ3["高手/排障"] --> L6["06 边界与验证<br/>怎么证明改动没坏"]
    L6 --> L7["07 隐式知识清单<br/>只在代码里的约定"]
    READ4["查词/找文件"] --> L0["00 术语表与源码查找手册<br/>消歧 + 术语 + 模块索引 + 查找手册"]
    READ5["想深入某个主题"] --> L8["docs/topics/ 22 篇专题"]
    L7 --> BACK["回到对应篇按锚点核对"]
    L0 -.->|需要深度| L8
    L1 -.->|需要深度| L8
    L2 -.->|需要深度| L8
    L3 -.->|需要深度| L8
```

| 你是 | 从哪读起 | 读完能 |
|---|---|---|
| 新手 | 01 → 02 → 03 | 说清一次对话从输入到日志的完整路径 |
| 熟手 | 02 → 04 | 解释日志模型、恢复与投影 |
| 查词或找文件 | 00 | 按名字认出该查哪个实体、按功能找到文件 |
| 高手/排障 | 06 → 07 | 用证据定位行为回归、理解隐式约定 |
| 想深入某个主题 | `docs/topics/` | 跨层深度内容（消息、工具、插件、LLM、数据平面等） |

## 篇目索引

| 篇 | 主题 | 层级 |
|---|---|---|
| [00-术语表与源码查找手册.md](00-术语表与源码查找手册.md) | 五件套：同名消歧、术语表、模块索引、源码查找手册、检索配方 | L0 导航 |
| [01-系统骨架与启动.md](01-系统骨架与启动.md) | `runCli` → `runProfile` → `boot()` → `mountRootInclude` → Loader 激活；失败回滚 | L1 地图 |
| [02-一次真实对话-主链路走读.md](02-一次真实对话-主链路走读.md) | `kick` → `turn` → `preStep` → `step`；流错误分流、重试、max-tokens 粘性 | L2 走读 |
| [03-逐环节拆解-请求与工具流水线.md](03-逐环节拆解-请求与工具流水线.md) | 请求构建、`ToolsService.execute`、`executeToolBatch` 分类与按序提交、中断 skip | L3 拆解 |
| [04-会话日志与数据模型.md](04-会话日志与数据模型.md) | 14 种基础 `SessionEvent`、`SessionData` 句柄契约、append/flush 分离、投影 | L4 数据 |
| [05-启动与配置-Profile与Bundle.md](05-启动与配置-Profile与Bundle.md) | profile 目录、7 个 bundle、`cordis.patch.yml` 层序与覆盖规则 | L4 配置 |
| [06-边界与验证.md](06-边界与验证.md) | 沙箱三模式、审批、提问、守卫、槽授权四层边界 | L3 验证 |
| [07-隐式知识清单.md](07-隐式知识清单.md) | 按子系统分组的隐式约定，可当 checklist | L1 速查 |
| [anchor-ledger.md](anchor-ledger.md) | 全库锚点统计、校验方式、本次重写修掉的系统性错误 | 台账 |
| [coverage-inventory.md](coverage-inventory.md) | 覆盖矩阵：哪些主题已有文档、覆盖到哪一层 | 台账 |

## 专题库

跨层深度内容在 [`docs/topics/`](../topics/README.md)，共 22 篇，覆盖消息驱动、插件管理、工具系统、LLM 适配器、数据平面、会话检索与压缩、Shell 与文件系统、存储与附件、计划目标与交付物、MCP 与连接器、子代理与协作、设置凭证与交互、SDK 与 ACP、工作流编排、后台任务、Web 访问、语言服务、计算机使用、浏览器工具等。

## 记法约定

- **符号+偏移**：`packages/core/agent/src/types.ts:InboxTarget+0` 指「InboxTarget 声明处起 +0 行」；`+N` 表示从声明行向后偏移 N 行。
- **必须带路径**：不带路径的裸符号锚点逃过 `ts_sweep.py` 校验，是上一版文档腐烂的主因，本版禁止单独使用。
- **抽象类用类级锚点**：`ts_anchor.py` 不识别 `abstract` 方法，只能用 `Cls+0`。
- **锚点已验证**：全部锚点经 `scripts/source-reader/ts_anchor.py` 与 `ts_sweep.py` 核对。

## 维护

- 改代码后：跑 `python3 scripts/source-reader/ts_sweep.py docs/sourceReader/`，把结果更新到 [anchor-ledger.md](anchor-ledger.md) 顶部的「全库终验结果」行；
- 发现文档与代码矛盾：以工作区代码为准，修正篇目对应锚点；
- 新增隐式约定：追加到 07 篇对应分组，并回链到展开它的篇目；
- 新增专题：写进 `docs/topics/` 并在其 [README](../topics/README.md) 登记。

---

*生成时间：2026-12-18 | 代码基准：当前分支工作区磁盘状态 | 完整模式 v2.0*
