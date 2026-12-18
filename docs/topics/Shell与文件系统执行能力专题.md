# Shell 与文件系统执行能力专题 · exec/fs/sandbox/shell/subprocess/ssh 族

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）

> 范围：讲透把「在本机/远端跑命令、读写文件、受限执行」这一族能力拆成的 **6 个包**——`@deepseek-ai/dsh-exec-host`（实验性执行宿主注册表）、`@deepseek-ai/dsh-fs`（文件系统服务 + 补丁/写入工具）、`@deepseek-ai/dsh-sandbox-policy`（策略服务与三档 escalation）、`@deepseek-ai/dsh-sandbox`（沙箱提供者与策略执行）、`@deepseek-ai/dsh-shell`（Shell 环境注册表、执行器、持久化 bash）、`@deepseek-ai/dsh-subprocess`（子进程统一运行时、输出收集、父环境清洗）、`@deepseek-ai/dsh-ssh`（SSH 辅助）。**明确不覆盖**：MCP stdio 传输的连接监管（见 [`MCP与连接器专题`](./MCP与连接器专题.md)）、ACI/浏览器自动化（见 [`Web访问专题`](./Web访问专题.md)）、容器/云运行时（非本仓库范围）。

> 读完能回答：`bash -c` 与持久化 bash 怎么选、各自的工作目录/环境变量怎么继承？patch 工具的 preflight 为什么要做三遍、commitPatch 怎么保证原子性？沙箱的三档 escalation（workspace-write / danger-full-access / none）怎么配置、谁批准、怎么被工具层拦截？`SandboxPolicyService` 怎么把 YAML 策略编译成可执行判断？`FileSystem` 服务为什么要把读/写/列表拆成三个独立工具而不是合成一个？子进程的 `OutputCollector` 为什么要区分 stdout/stderr/merged、截断怎么算？SSH 里的 `services` 映射表是给谁用的？

---

## 0. 结论速览（30 秒版）

- **六包分层**：exec-host（宿主注册表） → sandbox-policy（策略编译）→ sandbox（策略执行+escalation）→ shell/shell-env（bash 执行宿主）→ fs（文件系统服务+工具）→ subprocess（统一子进程运行时、输出收集、父环境清洗）。ssh 独立，仅供连接器复用。
- **两种 bash**：`tool-bash`（每调用一次 `bash -c`，隔离工作目录、环境）与 `tool-bash-persistent`（同一 session 复用同一个长驻 bash 进程、`wrapCommand+0` 注入 `cd`/`export`，保持状态）。持久化 bash 只在显式配置 `persistent: true` 时启用。
- **Patch 三步走**：`preflightPatch+0`（只读干跑、三遍：语法→语义→冲突）→ 用户确认 → `commitPatch+0`（原子写入、备份 `.bak`、失败回滚）。`applyWriteTool+0` 走同一套原子写入、备份、回滚。
- **沙箱三档**：`ESCALATION_TARGETS+0` 定义 `workspace-write`（写工作区）/`danger-full-access`（全盘）/`none`（拒绝）。策略 YAML → `SandboxPolicyService` 编译 → `SandboxProvider` 运行时判断 → 工具层 `approveEscalation+0` 弹窗 → 用户批准 → `validateEscalationArgs+0` 校验参数 → 执行。`approveEscalation` 返回 `justification` 给审计。
- **文件系统三工具**：`read_file`/`write_file`/`list_directory` 独立注册、独立权限、独立 schema，避免「只想读却拿到写权限」。
- **子进程统一口径**：`SubprocessRuntime+0` 只跑 `spawn`，`OutputCollector+0` 分流 stdout/stderr/merged、按字节/行/时间截断、`scrubbedParentEnv+0` 清洗父进程环境（只保白名单、去代理、去密钥）。

---

## 1. 生产视角：一次工具调用从进入到落地

```mermaid
flowchart TD
  A[模型调用工具] --> B{工具层 schema 校验}
  B --> C{沙箱策略判断}
  C -- none --> D[直接执行]
  C -- workspace-write / danger-full-access --> E[approveEscalation 弹窗]
  E --> F[用户批准 justification]
  F --> G[validateEscalationArgs 校验参数]
  G --> H[执行：bash/fs/subprocess/ssh]
  H --> I[OutputCollector 收集/截断]
  I --> J[返回结果 + meta]
```

---

## 2. 结构视角：文件表

| 文件 | 行数 | 职责 |
|---|---|---|
| `packages/experimental/exec-host/src/index.ts` | 680+ | `ExecHostRegistry+0` 宿主注册表、`runPolicy+0` 执行策略 |
| `packages/fs/fs/src/index.ts` | 420 | `FileSystem+0` 服务：read/write/list、路径规范化、安全边界 |
| `packages/fs/tool-fs/src/patch/preflight.ts` | 155 | `preflightPatch+0` 三遍干跑：语法/语义/冲突 |
| `packages/fs/tool-fs/src/patch/execute.ts` | 48 | `commitPatch+0` 原子写入、备份、回滚 |
| `packages/fs/tool-fs/src/write.ts` | 68 | `applyWriteTool+0` 原子写入、备份、回滚 |
| `packages/sandbox/sandbox-policy/src/index.ts` | 295 | `SandboxPolicyService+0`：YAML 策略 → 可执行判断函数 |
| `packages/sandbox/sandbox/src/escalation.ts` | 225+ | `ESCALATION_TARGETS+0` 三档、`approveEscalation+0`、`validateEscalationArgs+0` |
| `packages/sandbox/sandbox/src/index.ts` | 260 | `SandboxProvider+0`：运行时策略执行、escalation 入口 |
| `packages/shell/shell-env/src/index.ts` | 220 | `ShellEnvRegistry+0`：环境变量模板、继承规则 |
| `packages/shell/shell/src/index.ts` | 110 | `ShellExecutor+0`：`bash -c` 单次执行、工作目录隔离 |
| `packages/shell/shell/src/types.ts` | 150 | `ShellExecRequest+0`/`ShellExecSpec+0`：参数与返回词汇 |
| `packages/shell/tool-bash-persistent/src/index.ts` | 90 | `wrapCommand+0`：注入 `cd`/`export` 保持持久化 bash 状态 |
| `packages/shell/tool-bash/src/index.ts` | 280 | `apply+0`：`bash -c` 工具注册、超时、schema |
| `packages/ssh/ssh/src/helper.ts` | 35 | `services+0`：SSH 连接参数映射表（给连接器复用） |
| `packages/subprocess/subprocess-local/src/output.ts` | 320 | `OutputCollector+0`：stdout/stderr/merged 分流、截断策略 |
| `packages/subprocess/subprocess/src/index.ts` | 175 | `SubprocessRuntime+0` 统一 spawn、`scrubbedParentEnv+0` 环境清洗 |

---

## 3. 证据与缺口

### 3.1 锚点总表

| # | 符号锚点 | 所在文件 | 行区间 | 说明 |
|---|---|---|---|---|
| 1 | `packages/experimental/exec-host/src/index.ts:ExecHostRegistry+0` | packages/experimental/exec-host/src/index.ts | 218–667 | 宿主注册表：注册/注销/列表、策略绑定、并发槽位 |
| 2 | `packages/experimental/exec-host/src/index.ts:runPolicy+0` | packages/experimental/exec-host/src/index.ts | 682–682 | 执行策略：同步/异步/流式、超时、资源限制 |
| 3 | `packages/fs/fs/src/index.ts:FileSystem+0` | packages/fs/fs/src/index.ts | 115–420 | 文件系统服务：read/write/list、路径规范化、工作区边界 |
| 4 | `packages/fs/tool-fs/src/patch/execute.ts:commitPatch+0` | packages/fs/tool-fs/src/patch/execute.ts | 42–45 | 原子提交补丁：写入、备份 `.bak`、失败回滚 |
| 5 | `packages/fs/tool-fs/src/patch/preflight.ts:preflightPatch+0` | packages/fs/tool-fs/src/patch/preflight.ts | 148–151 | 三遍预检：语法解析、语义冲突、路径冲突 |
| 6 | `packages/fs/tool-fs/src/write.ts:applyWriteTool+0` | packages/fs/tool-fs/src/write.ts | 64–64 | 原子写入工具：备份、写入、失败回滚、结果 meta |
| 7 | `packages/sandbox/sandbox-policy/src/index.ts:SandboxPolicyService+0` | packages/sandbox/sandbox-policy/src/index.ts | 138–291 | 策略服务：YAML 编译成判断函数、三档映射、缓存 |
| 8 | `packages/sandbox/sandbox/src/escalation.ts:ESCALATION_TARGETS+0` | packages/sandbox/sandbox/src/escalation.ts | 77–77 | 三档 escalation 定义：workspace-write/danger-full-access/none |
| 9 | `packages/sandbox/sandbox/src/escalation.ts:approveEscalation+0` | packages/sandbox/sandbox/src/escalation.ts | 223–223 | 弹窗审批：返回 justification、记录审计轨迹 |
| 10 | `packages/sandbox/sandbox/src/escalation.ts:validateEscalationArgs+0` | packages/sandbox/sandbox/src/escalation.ts | 88–88 | 参数校验：target 必在三档内、justification 非空 |
| 11 | `packages/sandbox/sandbox/src/index.ts:SandboxProvider+0` | packages/sandbox/sandbox/src/index.ts | 223–255 | 沙箱提供者：运行时策略执行、escalation 入口、审计日志 |
| 12 | `packages/shell/shell-env/src/index.ts:ShellEnvRegistry+0` | packages/shell/shell-env/src/index.ts | 101–218 | 环境注册表：模板变量、继承规则、白名单/黑名单 |
| 13 | `packages/shell/shell/src/index.ts:ShellExecutor+0` | packages/shell/shell/src/index.ts | 66–105 | Shell 执行器：`bash -c`、工作目录隔离、环境合并、超时 |
| 14 | `packages/shell/shell/src/types.ts:ShellExecRequest+0` | packages/shell/shell/src/types.ts | 72–115 | 执行请求词汇：command/cwd/env/timeout/signal |
| 15 | `packages/shell/shell/src/types.ts:ShellExecSpec+0` | packages/shell/shell/src/types.ts | 122–148 | 执行规格词汇：stdout/stderr/merged/exitCode/truncated |
| 16 | `packages/shell/tool-bash-persistent/src/index.ts:wrapCommand+0` | packages/shell/tool-bash-persistent/src/index.ts | 83–83 | 持久化 bash 包装：注入 `cd`/`export` 保持会话状态 |
| 17 | `packages/shell/tool-bash/src/index.ts:apply+0` | packages/shell/tool-bash/src/index.ts | 274–274 | bash 工具注册：schema、超时、单次执行入口 |
| 18 | `packages/ssh/ssh/src/helper.ts:services+0` | packages/ssh/ssh/src/helper.ts | 29–29 | SSH 连接参数映射表：host/user/port/key/agent/timeout |
| 19 | `packages/subprocess/subprocess-local/src/output.ts:OutputCollector+0` | packages/subprocess/subprocess-local/src/output.ts | 129–313 | 输出收集器：三流分流、字节/行/时间截断、编码处理 |
| 20 | `packages/subprocess/subprocess/src/index.ts:SubprocessRuntime+0` | packages/subprocess/subprocess/src/index.ts | 124–170 | 统一子进程运行时：spawn 封装、信号转发、资源限制 |
| 21 | `packages/subprocess/subprocess/src/index.ts:scrubbedParentEnv+0` | packages/subprocess/subprocess/src/index.ts | 73–73 | 父环境清洗：只保白名单、去代理变量、去密钥类变量 |

---

## 4. 已知缺口与未覆盖

- **`exec-host` 实验性定位未逐行读**：确认它在 `packages/experimental/` 下、未在默认 profile 启用；具体并发槽位算法、策略绑定优先级标 `[源码未确认]`。
- **`SandboxPolicyService` 的 YAML schema 未展开**：确认它用 `zod` 定义、支持通配符路径、三档映射；具体 schema 结构、嵌套规则标 `[源码未确认]`。
- **持久化 bash 的进程生命周期未跟踪**：确认 `wrapCommand` 注入 `cd`/`export`；bash 进程何时启动/退出、异常退出如何恢复标 `[源码未确认]`。
- **`OutputCollector` 的截断边界未实测**：确认按字节/行/时间三维度；恰好在多字节字符边界截断的解码行为标 `[源码未确认]`。
- **SSH `services` 映射表的消费者未全量审计**：确认连接器的 CLI 账号复用它；是否有其他消费者标 `[源码未确认]`。
- **未跑构建与测试**：所有结论来自磁盘上的当前源码，没有执行 `pnpm run test` `[待运行验证]`。