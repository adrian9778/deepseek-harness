[TOC]

# Shell 与文件系统执行能力专题：一次命令与一次改写，如何落到真实进程与真实磁盘

> 层级：专题（跨层深度内容，配合 `docs/sourceReader/` 01–07 分层导航使用）
> 范围：`packages/shell/*`、`packages/fs/*`、`packages/subprocess/*`、`packages/sandbox/*`、`packages/ssh/*`、`packages/terminal/*`、`packages/lsp/*` 与 exec-host 簇（`packages/experimental/exec-host`、`exec-host-local`、`exec-host-ssh`、`packages/fs/fs-exec-host`）。不覆盖：工具注册表与并发裁决、会话日志与投影、LLM 适配器、客户端 UI。

## 0. 结论速览

- **四个接缝都是 abstract Service，各只有一个实现槽位。** `ShellExecutor`/`FileSystem`/`SubprocessRuntime`/`SandboxProvider` 注册为 `ctx.shell`/`ctx.fs`/`ctx.subprocess`/`ctx.sandbox`；local、sandbox、ssh 是**替换**而非叠加，沙箱实现 `extends` 本地实现后只覆写少数方法。默认值只在 `resolve(request): Spec` 一处填满；工具层讲策略（加载期读 `sandboxMode`），执行层做策略（`SandboxedFileSystem.checkedTarget` 与 `ctx.sandbox.confine`）。
- **沙箱后端按平台固定成候选链，单候选不探测、跑不起来就 fail closed。** Linux `bwrap → landlock`、macOS `seatbelt`、Windows `windows-acl`，**绝不静默降级为不限制地执行**；Windows ACL 自报 `partial` 并经 `sandbox.enforcement` 告知模型。`bash` 在工具侧只有三态：前台等结果、挂成 job、超时提升（`kind:'promoted'`，不是杀掉）。
- **持久 shell 不走 `ctx.shell` 而走 `ctx.terminals`**，状态挂 `WeakMap<Agent,…>`，超时或中断一律 reset shell。**SSH 簇把本地实现搬到远端跑**：helper 在远端自起策略服务 + 沙箱化 fs + 本地进程与沙箱实现，三张 RPC 皮只转发，所以一个连接能供三件。exec-host 与 sandbox 是粒度差异而非层次差异。

## 1. 生产视角：模型按下回车之后

### 1.1 参与者、真实入口与前置条件

| 参与者 | 角色 | 关键约束 |
|---|---|---|
| `tool-bash`（`packages/shell/tool-bash/src/index.ts:apply+0`）、`tool-fs`（`packages/fs/tool-fs/src/write.ts:applyWriteTool+0`） | 校验参数、解析目录、收集 `DSH_*`、交 spec；写/改/打补丁/读/列目录 | 前者加载期读 `sandboxMode` 决定是否广告升级字段；后者每次变更先过 `fs/*-intent` 水瀑再进 `ctx.fs` |
| `ShellExecutor`（`packages/shell/shell/src/index.ts:ShellExecutor+0`）、`SubprocessRuntime`（`packages/subprocess/subprocess/src/index.ts:SubprocessRuntime+0`）、`FileSystem`（`packages/fs/fs/src/index.ts:FileSystem+0`）、`SandboxProvider`（`packages/sandbox/sandbox/src/index.ts:SandboxProvider+0`）、`SandboxPolicyService`（`packages/sandbox/sandbox-policy/src/index.ts:SandboxPolicyService+0`） | 请求解析成规格并执行；唯一进程原语 `spawn`/`spawnTerminal`；稳定 target 身份与原子变更；`confine(argv, policy)` 返回强制后 argv 或拒绝；每个操作边界解析一次模式 | 一个 context 只允许一个实现；进程原语不施加默认值；`sandboxMode` 基类返回 `undefined`；`confine` 必须 fail closed；强制型 fs、一次性 bash、terminal 后端读同一份解析 |

前置条件缺一条就起不来：装了沙箱执行器就必须装策略服务——`tool-bash` 在 `sandboxMode` 非 `undefined` 而 `ctx.get('sandboxPolicy')` 缺失时抛 `tool-bash: the mounted bash executor confines but ctx.sandboxPolicy is missing`（**加载期 fail loud**）；`terminal-bash` 在非 `danger-full-access` 且 `ctx.get('sandbox')` 为空时抛 `TerminalError(…, 'NO_SANDBOX')`。

### 1.2 生产主流程图与环节小结

```mermaid
flowchart TD
    M["模型发出 bash 调用"] --> V["validateBashArgs"]
    V --> AP{"带 sandbox_permissions?"}
    AP -->|带| ESC["approveBashEscalation"]
    AP -->|不带| WD
    ESC --> WD["workingDirectory.ensure"]
    WD --> ENV["shellEnv.collect：DSH_* 快照"]
    ENV --> RS["ctx.shell.resolve → ShellExecSpec"]
    RS --> MODE{"run_in_background / promoteOnTimeout"}
    MODE -->|前台| EX["ctx.shell.execute(spec)"]
    MODE -->|后台或提升| JOB["registry.start：jobs 持进程"]
    EX --> SP["spawnSpec → ctx.subprocess.spawn"]
    JOB --> SP
    SP --> CONF{"mode == danger-full-access"}
    CONF -->|是| RUN["spawn bash -c"]
    CONF -->|否| SB["ctx.sandbox.confine"]
    SB --> RUN
    RUN --> OUT["OutputCollector：尾部字节 + spill"]
    OUT --> RES["result()：exitCode/timedOut/aborted"]
    RES --> MARK["canonicalBashResult 追加 [exit code: N]"]
    MARK --> TR["tool/result 回填给模型"]
```

图注：三个分支点决定分叉——是否带升级字段（要不要弹审批）、是否进后台（谁持有进程句柄）、是否被沙箱包裹（argv 是否被改写）。`resolve` 在 `execute` **之前**，工具层因此拿到填满的 spec，超时是确定数字。

### 1.3 输入、处理环节、输出与接收方

**模型输入**：`command`（必填）、`workdir`（相对则拼到 session 工作目录）、`timeoutMs`（正数，否则 `invalid timeoutMs: expected a positive number`）、`run_in_background`、可选的 `sandbox_permissions` + `justification` 一对。**上下文输入**：`exec.agent.session`（决定工作目录、沙箱模式投影、观测态归属）与 `ctx.shellEnv.collect(exec)` 的 7 个 `DSH_*` 键（注册表在 `packages/shell/shell-env/src/index.ts:ShellEnvRegistry+0`）。**部署输入**：`bash-local` 的 `Config` 与策略服务的 `mode`/`workspaceRoot`。

| 环节 | 真实函数 | 产出 | 接收方 |
|---|---|---|---|
| 校验、目录解析、环境收集与默认化 | `validateBashArgs`、`resolveWorkdir` + `workingDirectory.ensure`；`ShellEnvRegistry.collect`、`LocalBashExecutor.resolve` | 抛 `ToolArgsError` 或绝对 `cwd`；冻结排序的 `Record<string,string>`；完整 `ShellExecSpec` | `ShellExecRequest.workdir`/`dshEnv`；`execute` 与 job 注册表 |
| 进程创建、输出回收与结果整形 | `ctx.subprocess.spawn(spec)`、`OutputCollector`（`packages/subprocess/subprocess-local/src/output.ts:OutputCollector+0`）、`canonicalBashResult` | `SubprocessHandle`、尾部字节 + `spillPath`、`stdout`/`stderr`/`sandbox{mode,denied,enforcement?}` | executor 的 `proc` 包装、`ShellProcessRead.delta`、结果渲染器 |

### 1.4 业务分支、异常表现与边界

| 情形 | 分支位置 | 模型看到的结果 | 副作用 |
|---|---|---|---|
| 命令非零退出 | `ShellProcessStatus` 判定 | `[exit code: N]` + 完整输出 | 无（非零退出是正常结果） |
| 超时：前台无 jobs / 前台有 jobs / 后台启动 | `deadline(…,'BASH_TIMEOUT')` / `promoteOnTimeout` / `onExpiry:'none'` | `timedOut:true` / `kind:'promoted'`+`jobId` / `kind:'background'`+`jobId` | kill 进程 / 进程继续跑被 jobs 接管 / 无 deadline |
| 工具调用被取消 | `exec.signal` abort | 抛 `toolAborted()` | `stop('tool call aborted')` 转发 |
| 沙箱拒绝写 / runner 自身失败 | `classifyDenial` 命中 `denialSignatures` / `classifyRunnerFailure` 命中 | `sandbox.denied:true` + `[sandbox: file access denied under <mode> mode]` / 抛 `SandboxUnavailableError` | 命令可能已部分执行 / **命令根本没运行** |
| 要求沙箱却无 provider；持久 shell 超时或 OOM | `spawnArgv`；`timeoutOf(...)` 非空 | `TerminalError` code `NO_SANDBOX`；`[Command timed out or OOM]` | 不 spawn；shell 被 reset |
| 写前没读过 / 版本已被改过 | `ObservedStateGate.editIntent`、intent 版本比对 | `edit requires reading "<path>" first`、`file changed since it was read` | 文件未被触碰 |
| 补丁 hunk 不匹配 / 提交中途失败 / SSH 断连 | `preflightPatch`、`commitPatch` 的 `catch`、`SshConnection.fail` | `cannot patch "<path>": hunk at patch line N (context) does not match`、`status:'unknown'`、`SSH helper disconnected; remote outcomes and cleanup are unknown` | 全部 refusal 一起返回 / 已完成的文件**不回滚** / 远端可能仍在跑 |

三条边界。**其一**，`stdoutMaxBytes` 只给进程内可信消费者，`bash` 工具不暴露它，模型只能拿截断尾部加一个 spill 路径。**其二**，同一 Agent 的持久 shell 调用被 `serialized(owner, op)` 串行化，并发两个 `bash` 不交错但排队。**其三**，`fs-local` 的 `moveFile` 在两端 `targetKey` 相同时抛 `FS_SAME_TARGET`，与补丁预检的错误码不共用。

## 2. 开发视角：代码在哪、怎么实现

### 2.1 实现地图

| 包 | 接缝与职责 |
|---|---|
| `shell/shell`、`bash-local`、`bash-sandbox`、`pwsh-local`、`pwsh-sandbox`；`shell/tool-bash`、`tool-bash-persistent`、`tool-pwsh`、`tool-pwsh-persistent`、`shell-env` | 定义 `ctx.shell`；`LocalBashExecutor`（真 bash、deadline、spill）；`SandboxBashExecutor.execute` 套 `ctx.sandbox`；PowerShell 方言含 `ENCODING_PREAMBLE`；三态分派与升级审批；借 PTY 复用 shell 状态；贡献式 `DSH_*` 注册表 |
| `fs/fs`、`fs-local`、`fs-sandbox`；`fs-observation-policy`、`fs-patch`、`fs-exec-host` | 定义 `ctx.fs`（16 个稳定错误码、`FsWriteIntent` 二元语义）；原子发布与按 targetKey 加锁；`checkedTarget` 围栏；读后写守卫挂 `fs/*-intent` 水瀑；Codex 四级匹配的移植；14 个远端文件操作 |
| `fs/tool-fs`、`tool-fs-search`、`tool-str-replace-editor`；`subprocess/subprocess`、`subprocess-local`、`win32-process` | 补丁预检/提交两阶段；`glob`/`grep` 走 `ctx.subprocess` 跑打包 ripgrep；字面匹配的编辑器；`SubprocessRuntime`、`scrubbedParentEnv`；`LocalSubprocessRuntime`、`OutputCollector`、Linux 进程范围；共享的 Win32 进程/stdio/Job Object 原语 |
| `ssh/ssh`、`fs-ssh`、`subprocess-ssh`、`sandbox-ssh`、`ssh-helper-runtime`；`terminal/terminal`、`terminal-bash` | 一条控制连接 + 一个 helper；三张 RPC 皮；SEA 单文件分发器；所有权与发布 + PTY 生命周期 |
| `lsp/lsp`、`lsp-stdio`、`tool-lsp`；`experimental/exec-host`、`exec-host-local`、`exec-host-ssh` | 扩展名路由与原子注册 + 每工作区单服务器实例 + 四个只读操作；具名执行宿主注册表与 `runPolicy` |

`tool-pwsh` 是 `tool-bash` 的 PowerShell 对照实现：同样的 `inject` 列表与同一份三态形状，`renderPwshResult`/`renderPwshPromoted`/`renderPwshJobRead` 三个渲染器与 bash 的分开写（包内注释标注这是有意的镜像）。`tool-pwsh-persistent` 复用同一套 PTY 复用机制，但**不能**像 bash 那样用环境变量装提示符，改为循环发送 `ENCODING_PREAMBLE + PWSH_PROMPT_SETUP` 直到拿到 `waitReason==='stdin_read'`；shell 意外退出时它先渲染 `[shell exited: code N]` 或 `[shell killed by signal: S]`，再用 `shells.reset(owner, 'persistent pwsh shell exited')` 重置并提示下一次从工作区重新开始。`win32-process` 被 `subprocess-local` 与 `sandbox-windows-acl` 共用，导出 `spawnCurrentTokenJobProcess`、`spawnInheritedJobProcess`、`terminateJob`、`probeCurrentTokenJobSupport`、`quoteArg` 等 FFI 绑定与 Job Object 操作，让「限制令牌 + 作业对象」与「普通继承令牌」两条 Windows 启动路径共用同一份 `CommandLineToArgvW` 引号规则。

### 2.2 技术前置条件：注册顺序、默认化与审批

四个接缝都是 `Service`，构造器里 `super(ctx,'shell')` / `'fs'` / `'subprocess'` / `'sandbox'` 完成声明。Cordis 保证同名服务只能有一个实例，所以「同时装 `bash-local` 与 `bash-sandbox`」是覆盖而非合并——这正是 `bash-sandbox` 的 `inject` 为 `['subprocess','sandbox','sandboxPolicy']` 而非 `['shell',…]` 的原因：它是替换品，不是增强器。

**为什么 `resolve` 必须单独一步**：`ShellExecRequest`（`packages/shell/shell/src/types.ts:ShellExecRequest+0`）四个字段都可选，`ShellExecSpec`（`packages/shell/shell/src/types.ts:ShellExecSpec+0`）全部必填，默认化只写在拥有者实现的显式 `resolve(request): Spec` 里，绝不是 `run()` 中的隐藏 `?? default`。好处有二：工具层能在执行前用确定数字算等待预算（`tool-bash` 把 `spec.timeoutMs` 交给 `registry.wait`）；子类只覆写 `resolve` 就能把默认策略盖进去——`SandboxBashExecutor.resolve` 只加一句 `sandboxPolicy: request.sandboxPolicy ?? this.ctx.sandboxPolicy.resolve()`。

**权限与审批**：升级不是「打开开关」而是有状态的审批链。两个字段必须成对，否则 `validateEscalationArgs` 抛 `SANDBOX_ESCALATION_INVALID_ARGUMENT`（`packages/sandbox/sandbox/src/escalation.ts:validateEscalationArgs+0`）；通过后 `approveEscalation` 走 `ctx.approval`（`packages/sandbox/sandbox/src/escalation.ts:approveEscalation+0`），结果 `allowed-once | rejected | cancelled | unavailable`。合法性判定在**执行期**而非 schema：schema 的 enum 永远是完整的 `ESCALATION_TARGETS`（`packages/sandbox/sandbox/src/escalation.ts:ESCALATION_TARGETS+0`），因为 schema 是注册表全局的，而「当前会话能升到哪一档」是每次调用的真相。

### 2.4 字段、状态与响应形态

**target 与 version 是不透明令牌**。`FsTarget` 由 `targetKey` 与 `displayPath` 组成：`displayPath` 给人看（保留用户输入的符号链接拼写），`targetKey` 是 realpath 身份，用作稳定键与真实 I/O 路径；`fs-local` 的 `processPath` 直接返回 `String(target.targetKey)`，所以「同一文件经由不同符号链接访问」共享同一个 stale 守卫。`FsVersion` 同为 `Branded` 令牌，消费者不得解析——`fs-ssh` 原样塞进 RPC 帧，`fs-exec-host` 原样转发。**写意图是二元的**：`FsWriteIntent` 只有 `{kind:'createIfAbsent'}` 与 `{kind:'replaceIfVersion', version}`，**省略 intent 就是无条件覆盖**，`ObservedStateGate.writeIntent` 据此决定给哪一个。

**状态挂在哪**：观测态挂在 `ObservedStateGate` 的 `private observed = new WeakMap<object, Map<string, FsObservation>>()`，外层键 `agent?.session`、内层键 `targetKey`；`WeakMap` 让 session 回收时守卫表自动消失，`ctx.effect` 的 dispose 仍调 `gate.clear()` 保证 HMR 安全。持久 shell 挂在 `WeakMap<Agent, TerminalSessionId>`，组合卸载时 abort lifecycle 并 kill 全部 live session。**响应形态**：`bash` 结果是三个互斥形状的联合——`{kind:'background',jobId,cwd}`、`{kind:'promoted',cwd,jobId,timeoutMs,output}`、`{kind:'foreground',cwd,exitCode,signal,timedOut,aborted,stopped?,timeoutMs,stdout,stderr,sandbox?}`；`sandbox` 段只在沙箱执行器出现。

### 2.5 核心机制

#### 2.5.1 一个接缝多种实现：分层关系

```mermaid
flowchart LR
    S1["ctx.shell"] --> L1["LocalBashExecutor"]
    S1 --> C1["SandboxBashExecutor"]
    S2["ctx.fs"] --> L2["LocalFileSystem"]
    S2 --> C2["SandboxedFileSystem"]
    S2 --> R1["SshFileSystem"]
    S3["ctx.subprocess"] --> L3["LocalSubprocessRuntime"]
    S3 --> R2["SshSubprocessRuntime"]
    S4["ctx.sandbox"] --> L4["LocalSandboxProvider"]
    S4 --> R4["SshSandboxProvider"]
    C1 -.extends.-> L1
    C2 -.extends.-> L2
    L4 --> B["bwrap / landlock / seatbelt / windows-acl"]
    R1 --> H["远端 helper：自起本地实现栈"]
    R2 --> H
    R4 --> H
```

图注：虚线是「继承复用」——沙箱实现继承本地实现后只覆写少数方法；实线是「替换挂载」——同一接缝同一时刻只有一个实现。右下角是 SSH 那簇的关键：三个远端实现都指向**同一个** helper 进程，而 helper 内部跑的又是本地实现栈。

**为什么 SSH 一个连接能同时供三件**：`packages/ssh/ssh/src/helper.ts:services+0` 在远端构造了一个完整的小 Cordis 组合——`SandboxPolicyService`（`mode:'read-only'`、`workspaceRoot:process.cwd()`）、`SandboxedFileSystem`、`LocalSubprocessRuntime`、`LocalSandboxProvider`。所以远端的「文件系统」其实是 `SandboxedFileSystem`（自带围栏），「沙箱」其实是 `LocalSandboxProvider`（自带平台候选链）；三张 RPC 皮只是把接缝方法逐个翻成 `ctx.ssh.request(method, params, schema, signal)`，本地与远端因此共享同一套语义。

**远端要装什么、怎么归一失败**：helper 是 SEA（single executable application，单文件可执行体），`runSshHelperRuntime` 先用 `isSea()` 确认运行在 SEA 里，再把 `@deepseek-ai/node-addon-system-<platform>-<arch>/package.json` 重定向到 `<exeDir>/native/system/package.json`——Landlock launcher 要在 SEA 的虚拟文件系统之外执行，所以远端需要的是**一个带 `helperHash` 校验的 helper 可执行体加它的 native 目录**，而不是一份 `node_modules`。`SshConnection` 用 `-M -S <controlPath> -o ControlPersist=no` 建一条不重连的控制连接，握手时 `hello.hash !== helperHash` 就拒绝，随后靠 `setInterval(leaseMs/3)` 心跳维持租约；`fail()` 触发后 abort lifetime、关 rpc、逆序销毁 socket 并 SIGTERM 子进程。`SshSandboxProvider.confine` 把远端返回的 `backend` 与其余 facts 拆开，`backend` 只用于更新本地缓存的 `description`，其余原样上抛，catch 里任何错误都变成 `new SandboxUnavailableError(policy.mode, message)`——对调用方而言「远端沙箱不可用」与「本地沙箱不可用」必须是同一个结论；`SshFileSystem.call` 同理，已知 code 原样保留，其余归一成 `FS_IO_ERROR`。

#### 2.5.2 一次 bash 工具调用的完整链路（函数级）

| 步 | 函数 | 读什么 | 写什么 / 抛什么 |
|---|---|---|---|
| 1 | `validateBashArgs` / `approveBashEscalation` | `args.timeoutMs`、两个升级字段、standing policy | 抛 `ToolArgsError` 或 `SANDBOX_ESCALATION_INVALID_ARGUMENT`；返回新 `SandboxMode` |
| 2 | `ShellEnvRegistry.collect`；`ctx.shell.resolve` | 全部 contributor；`ShellExecRequest` + 实现 `Config` | 冻结排序的 `Record<string,string>`；`ShellExecSpec` |
| 3 | `ctx.shell.execute` → `spawnSpec`；`ctx.sandbox.confine` | spec、argv、policy | `ShellExecution`；`ConfinedArgv`，无候选抛 `SandboxUnavailableError` |
| 4 | `ctx.subprocess.spawn` → `readOutput` | spec、偏移 | `SubprocessHandle`；`ShellProcessRead{delta,lossy,stdoutSpillPath?}` |
| 5 | `result` → `canonicalBashResult` | 句柄状态、`cwd` | `ShellRunResult`（只有基础设施失败才 reject）；工具输出含 `[exit code: N]` |

第 6 步的环境擦洗值得展开：`scrubbedParentEnv`（`packages/subprocess/subprocess/src/index.ts:scrubbedParentEnv+0`）用 `SENSITIVE_ENV_PATTERN = /KEY|PASSWORD|SECRET|TOKEN/i` 与「所有 `DSH_*` 名」两条规则擦掉父环境，再叠加 `proxyEnvironmentForChild()`。擦洗之后才合并 executor 给的 `env`，因此 `DSH_*` 只能由 `shell-env` 注册表产生，模型无法通过 `env` 参数伪造——`bash` 工具根本不暴露 `env` 参数。

#### 2.5.3 持久 shell 与一次性 shell

| 维度 | `tool-bash` | `tool-bash-persistent` |
|---|---|---|
| 注入的服务；状态挂载点 | `tools`、`shell`、`systemPrompt`、`shellEnv`、`workingDirectory`；无状态 | `tools`、`terminals`、`workingDirectory`；`persistentShells` 的 `WeakMap<Agent, TerminalSessionId>` |
| 进程模型与会话状态 | 每次调用一个 `bash -c` 子进程，无状态 | 每个 Agent 一个常驻 PTY，cwd、导出变量、函数定义都在 PTY 里延续 |
| 超时与取消 | `deadline(...)` 杀进程，或提升成 job；`stop('tool call aborted')` 转发 | `deadline(upstream, timeoutMs, PERSISTENT_BASH_TIMEOUT)` → **reset shell**；abort 后 reset 并返回空串 |
| 输出截断；结果标记与并发 | `OutputCollector` 尾部 + spill 文件；`[exit code: N]` | 1000 行一页的 scrollback + `maxOutputChars` 截断；`[Command finished with exit code N]`，同一 owner 被 `serialized(owner, op)` 串行化 |

持久 shell 有三个不显然的细节。**其一**，命令包装必须落在**单物理行**（`wrapCommand`，`packages/shell/tool-bash-persistent/src/index.ts:wrapCommand+0`）：交互式 bash 遇到内嵌换行会先打印 PS2 提示符、把提示符源码泄进结果，因此包装文本是 `printf '%s\n' <quoted start>; eval -- <quoted command>; __dsh_persistent_bash_status=$?; printf '%s%s\n' <quoted end> "$__dsh_persistent_bash_status"`，`quoteForBash` 用 `$'...'` 转义 `\`、`'`、`\r`、`\n`。**其二**，创建时立刻发 `stty -echo; set +H`：关回显避免命令被 PTY 回显、关历史展开避免 `!` 被 bash 解释，但**不**改写提示符，因为 `terminal-bash` 后端要靠自己的 `CONTROLLED_PROMPT` 做就绪检测。**其三**，就绪与退出用两套证据：`sessionStatus.kind==='exited'` 说明 shell 死了（防「命令里写了 `exit`」的竞态），`waitReason==='stdin_read'` 说明命令交回控制权。

#### 2.5.4 沙箱后端的选择、探测与降级

平台候选链写在 `sandbox-local` 的 `PLATFORM_CHAINS`：Linux `['bwrap','landlock']`、macOS `['seatbelt']`、Windows `['windows-acl']`。选择顺序是「先按平台取链，链上多于一个候选才探测仲裁」，**单候选不探测**——单候选探测失败后也没备选，探测只会把一次可以 fail closed 的执行变成一次虚假的「不可用」。探测方式是用只读 profile 跑一次空命令（bwrap 跑 `bwrap <profile> -- true`，seatbelt 跑 `sandbox-exec -p <profile> -- true`，landlock 走 launcher 的 `probe()`，windows-acl 走 runner 的 `--mode read-only -- cmd /c exit 0`），判定结果被 `chainVerdict()` 缓存；链上全不可用时 `selectRunner` 抛 `SandboxUnavailableError`，消息带 `refusing to run the command unconfined` 与安装建议。

强制强度不是二元的：`STATIC_ENFORCEMENT` 把 bwrap、landlock、seatbelt 标成 `'full'`，把 `'windows-acl'` 标成 `'partial'`——Windows 的读、网络、进程可见性都不受 `WRITE_RESTRICTED` 令牌限制，NTFS 硬链接还能把已授权工作区内的文件别名到区外。这些事实经 `SandboxBackendDescription.enforcement` 传到模型看到的 `sandbox.enforcement`，所以**降级是有告知的**。

降级有两条完全不同的路径，绝不能混：**runner 失败**（沙箱程序自己跑不起来）与**策略拒绝**（沙箱正常工作、命令被拒）。前者优先判定，因为命令根本没执行，`classifyRunnerFailure(exitCode, stderr, rules)` 命中后直接抛 `SandboxUnavailableError`；后者用该后端**自己的** `denialSignatures` 判，`bwrap` 与 `seatbelt` 的方言不同，绝不能取并集。拒绝信息的消费顺序固定：先按 `allowedExitCodes` 过滤、再按 `informationalLines` 整行精确剔除、最后对剩余 stderr 行大小写不敏感匹配 `fatalSignatures`——landlock 的 `${LAUNCHER_BIN}: partial enforcement (older Landlock ABI)` 就是被 `informationalLines` 剔除的例子，旧内核的降级提示不该被当成 runner 崩溃。

#### 2.5.5 fs 的读、写与补丁

`fs-local` 的写入是原子的：`stagingDirectoryName(path)` 生成 `` `.${basename(path)}.${process.pid}.${randomUUID()}.tmpdir` ``，暂存后由共享的 `fileOperation` 发布，Windows 上走 `replaceFileWin32` 与 `copyFileDaclWin32` 保留 ACL；同一目标的两个写者因为 UUID 不同**绝不共用暂存目录**。串行化在 `withLocks(keys)`：先 `new Set` 去重再字典序排序取锁、内层先释放，避免并发 `moveFile` 死锁。

`fs-patch` 的匹配规则来自 OpenAI Codex 的 `NormalizeToLf`，`MATCH_PASSES` 四级递进：原文 → 去尾空白 → 去首尾空白 → 标点归一（连字符变体、弯引号、不换行空格各归一到 ASCII）。`applyHunks` 先按 `context` 锚点定位，`oldLines` 为空视为纯插入，定位失败且模式末行为空时去掉尾空行重试一次，成功后按起点排序再**逆序**应用；失败返回 `{ok:false, failure}` 且**不产生半成品文本**，结构带 `stage:'context'|'oldLines'`、`searchStart`、`pattern`。

补丁在工具层是两阶段。`preflightPatch`（`packages/fs/tool-fs/src/patch/preflight.ts:preflightPatch+0`）用 `Map<FsTargetKey, SimulatedFile>` 做**只读模拟**，收集**全部**独立 refusal 而不短路，任何一个 refusal 就禁止提交；`commitPatch`（`packages/fs/tool-fs/src/patch/execute.ts:commitPatch+0`）逐条提交，首个非 `completed` 就 break 且**不回滚**，catch 里用 `started && (FS_ABORTED || (FS_IO_ERROR && 目标确实变了))` 判 `uncertain`，标 `status:'unknown'` 并提示重读——判「目标确实变了」用的是**不带 signal** 的 `fs.stat`，因为被取消的调用不应该取消独立的结果检查。`tool-str-replace-editor` 是另一条老路：走 `ctx.fs` 直接读改写，对 `old_str` 做**字面匹配**、没有四级递进，所以模型把全角引号或缩进写歪时不会被自动纠正，只会拿到 `No replacement was performed, old_str … did not appear verbatim in <path>.`。

#### 2.5.6 LSP 与 terminal

`lsp` 接缝只暴露四个归一化查询：`goToDefinition`、`findReferences`、`goToImplementation`、`hover`，**没有 JSON-RPC 逃生口**。路由键是文件**最后一段扩展名**（`finalExtension` 把 `Foo.TS` 与 `foo.d.ts` 都归到 `.ts`），因此查询结果与注册顺序无关。`registerProvider` 先全部校验再一次性发布：id 非空未重复、扩展名非空且合法、语言 id 非空、provider 内无重复、跨 provider 无冲突，全部通过后才用一个 `ctx.effect` 同时占用 id 与扩展名。`lsp-stdio` 是通用 stdio 后端：一张 `servers` 表，每个条目注册一个独立 provider，每个 provider 对**每个规范化工作区**懒加载并单飞一个服务器进程，用瞬时打开的方式同步文档（不长期持有 `didOpen`），只读查询失败就替换传输；它注入 `fs` 与 `subprocess`，本地与远端实现因此共用同一个宿主。`tool-lsp` 四个操作共用一个 schema，坐标是**一基 UTF-16**，`findReferences` 包含声明本身，默认超时 60000 毫秒。

#### 2.5.7 exec-host 是什么

exec-host 把「工具拥有的函数」放进远端常驻守护进程里跑，而不是把命令丢过去。`ExecHostRegistry`（`packages/experimental/exec-host/src/index.ts:ExecHostRegistry+0`）持有具名执行宿主的注册表，`define(op, {result})` 把一个函数定义成可运行的操作，`handle` 指定在哪台宿主上跑。一次运行的三个部分被明确切开：daemon 侧的 I/O（远端函数体）、宿主侧的状态变更（通过 `env.origin` 回调上来的 handler，或调用返回后的普通代码）、模型侧格式化（工具的 `output.render`）。

它与 sandbox/subprocess 的边界是**粒度**而不是层次：sandbox 与 subprocess 管「这一条命令怎么被执行、怎么被限制」，exec-host 管「这一批 I/O 在离数据最近的地方执行」。`runPolicy`（`packages/experimental/exec-host/src/index.ts:runPolicy+0`）只把 `mode`、`workspaceRoot`、`additionalWritableRoots` 送过去，**剥掉 `sessionId`**——会话身份留在宿主侧。远端能用的 runner 只有 `bwrap`（`PLATFORM_RUNNERS` 里 linux 只有一项），因为守护进程是单个 JS 文件，装不下需要原生可执行体的 Landlock launcher、macOS runner 与 Windows runner；没有可用 runner 的 daemon 仍然接受受限策略，会围栏文件写并**拒绝每条命令**，而不是放行。`experimental/` 的含义由 `packages/README.md` 给出：这一组是「评估中的能力」，状态与支持策略独立于发布、安装与可选交付，对本篇的影响是 exec-host 的协议版本、能力集合与 `define` 签名都可能变；而 `packages/shell`、`packages/fs`、`packages/subprocess`、`packages/sandbox` 是稳定产品组。

### 2.6 配置表与异常对照表

| 配置项 | 所在包 | 默认值 | 说明 |
|---|---|---|---|
| `timeoutMs` / `maxTimeoutMs` / `maxOutputBytes` / `maxSpillBytes` / `graceMs` | `bash-local` | 120000 / 600000 / 64000 / 64 MiB / 3000 | 默认超时与上界、stdout 收集与 spill 上限、SIGTERM 到 SIGKILL 的窗口 |
| `enableRunInBackground` / `promoteOnTimeout`；`backendType` / `timeoutMs` / `maxOutputChars` | `tool-bash`；`tool-bash-persistent` | `true`/`true`；`'shell'`/300000/16000 | 后者依赖前者；持久 shell 默认后端与输出上限 |
| `mode` / `workspaceRoot` / `additionalWritableRoots` | `sandbox-policy` | `'read-only'` / `process.cwd()` / `[]` | fail-safe 默认；根必须绝对路径且无 NUL；额外根构造期冻结去重 |
| `probeTimeoutMs`；`cwd` / `diffBasisMaxBytes`；`host`/`helper`/`helperHash`/`leaseMs` | `sandbox-local`；`fs-local`；`ssh` | 5000；`process.cwd()`/10 MiB；前三必填、30000 | 单次 runner 探测上限；覆盖 diff 单侧上限；helper 摘要不匹配直接拒绝连接 |

### 2.7 验证方式与可观察结果

**模型侧可观察**：`[exit code: N]`、`[sandbox: file access denied under <mode> mode]`、`[sandbox: escalation available — retry this exact …]`、`[sandbox: the sandbox runner itself failed under <mode> mode — the command did not run]`、`[Command finished with exit code N]`、`[Command timed out or OOM]`、`<response clipped>`——这些字符串是「环境限制」与「命令写错」的唯一区分依据。**结果字段可观察**：`sandbox.mode`/`denied`/`enforcement`/`runnerFailed`/`remote`，补丁结果的 `outcomes[].status` 与 `affectedPaths`。**静态验证**：本篇锚点由 `python3 docs/sourceReader/.progress/ts_anchor.py` 校验，判定落在符号体内。**行为验证**：`fs-local` 与 `subprocess-local` 的 `internals` 是测试钩子，把原生发布步骤与 spawn 转发成可控实现，只用于测试，不是产品配置项。

## 3. 证据与缺口

- **`packages/fs/fs-env` 无法核实**：该包名出现在 `packages/fs/` 目录列表里，但当前工作区没有 `packages/fs/fs-env/src/` 目录（`ls` 返回 `No such file or directory`）。[源码未找到]
- **两处只到入口级**：`subprocess-local` 的 `linux-scope.ts`、`windows-job.ts`、`process-inspector.ts` 合计约 2600 行，本篇只确认 `LocalSubprocessRuntime` 持有 `LinuxScopeSelector` 与宿主退出终结；`sandbox-windows-acl` 的 `token.ts`/`ffi.ts`/`acl.ts` 只引用了包注释与 `workspaceWriteSid` 的派生语义。三处工具同理——`tool-str-replace-editor`（537 行）只读了 `apply`、`name`、`inject`、`Config` 与 "did not appear verbatim" 这条路径，`tool-fs-search` 的 `search-core.ts`、exec-host 的 `protocol.ts`（约 1000 行）只到结果保留与握手层。[源码未确认]

- **未跑任何构建或测试**：本篇结论全部来自当前工作区源码阅读与锚点校验，没有执行 `pnpm run test`、`typecheck` 或真实 `bash` 调用交叉验证运行时行为。[待运行验证]
