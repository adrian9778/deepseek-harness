# sourceReader · DeepSeek Harness Source Document Library

English | [中文](README.zh.md)

> A reproducible source-code documentation organized as a **four-tier documentation library**: usage first, then where the code lives. All behavior verified one by one against the 2026-12-16 workspace (branch adrian); **symbol+offset** anchors are all verified parseable by script.

## What This Is

DeepSeek Harness is an all-plugin Cordis agent harness: profile launch → Loader mounting the plugin tree → Agent loop (turn/step) → model request → tool execution → session log persisted to disk. This documentation library splits that main path into 7 topic documents plus 1 navigation, unfolding in the order "summary first, then tiers", with tables, diagrams, and checklists presented in alternation.

## Learning Path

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
    L7 --> BACK["回到对应篇按锚点核对"]
    L1 -.->|需要深度| L8
    L2 -.->|需要深度| L8
```

| Who you are | Where to start | What you can do after |
|---|---|---|
| Newcomer | 01 → 02 → 03 | Explain the complete path of one conversation from input to log |
| Experienced | 02 → 04 | Explain the log model, recovery, and projection |
| Message-driven deep dive | **08** | Tie the four layers of the message mechanism — Message/inbox/source/section — into one line |
| Expert / troubleshooting | 06 → 07 | Locate behavior regressions with evidence and understand implicit conventions |

## Document Index

| Document | Subject | Tier |
|---|---|---|
| [01-系统骨架与启动.md](01-系统骨架与启动.md) | profile/bundle launch, core package inventory, turn skeleton, 9 common error classes | L1 map |
| [02-一次真实对话-主链路走读.md](02-一次真实对话-主链路走读.md) | preStep/step full flow, failure retries, batch tool execution | L2 walkthrough |
| [03-逐环节拆解-请求与工具流水线.md](03-逐环节拆解-请求与工具流水线.md) | request assembly three-stage form, ToolStep capture, tool execution pipeline, concurrency adjudication | L3 breakdown |
| [04-会话日志与数据模型.md](04-会话日志与数据模型.md) | SessionEvent vocabulary, surface, event service layer, jsonl/sqlite persistence, rebuild | L4 data |
| [05-启动与配置-Profile与Bundle.md](05-启动与配置-Profile与Bundle.md) | five-layer patch stacking, bundle platform/version gates, ESM resolution | L4 config |
| [06-边界与验证.md](06-边界与验证.md) | four-tier verification, surface-to-surface evidence matching, snapshot replay standing | L3 verification |
| [07-隐式知识清单.md](07-隐式知识清单.md) | 25 implicit conventions, grouped by subsystem, usable as a checklist | L1 quick reference |
| [消息驱动专题.md](../topics/消息驱动专题.md) | **core topic**: Message vocabulary, two-level inbox, source panorama, section assembly, message flow | L4 data flow |
| [插件管理专题.md](../topics/插件管理专题.md) | plugin generation/mounting/lifecycle, PluginManager transactions, bundle platform gates, registry, plugin page | L4 component |

## Notation Conventions

- **Symbol+offset**: `packages/core/agent/src/types.ts:InboxTarget+0` means "InboxTarget's declaration plus 0 lines"; `+N` means N lines after the declaration line. References without a stable offset write only the symbol (e.g. `#appendEvents`).
- **Anchors verified**: all anchors checked by the `docs/sourceReader/.progress/ts_anchor.py` script (declaration line + offset falls inside the method body).
- **[TOC] + section headings**: each document carries its own table of contents, suited to offline reading.

## Maintenance

- After code changes: run the commands in the "Boundaries and Verification" section of the affected document, then check that the anchors in the text still resolve;
- When a contradiction between documentation and code is found: take the workspace code as authoritative and fix the affected document's anchors (this is the only remediation path for "documentation goes stale");
- New implicit convention: append it to the matching group of document 07 and back-link to the document that expands it.