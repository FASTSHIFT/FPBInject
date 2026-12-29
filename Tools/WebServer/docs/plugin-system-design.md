# 插件系统设计（Plugin System）

> 状态：已实现（M1–M3：框架 + 三个插件，CLI 形态，真机验收通过）
> 范围：第一阶段仅 CLI，Web UI 不动；面向 AI/脚本调用优化。
> 前置阅读：`exec-command-design.md`、`python-sdk-design.md`、`inject-function-refactor-proposal.md`

## 1. 背景与目标

### 1.1 问题

fpbinject 的原子能力（exec / mem-* / file-* / inject / serial-*）已经完整，但真实调试
流程大多是**多步 + 等待条件 + 失败恢复**的组合：解锁 DebugMonitor 要进交互控制台等提示符、
失败要发 Ctrl-C 恢复；重启后要按固定顺序恢复现场；测一个函数的 cache/cycle 要手写包装补丁、
填地址、算差值。这些流程目前靠使用者照文档手工执行，步骤多、坑多、容易把设备留在中间状态。

### 1.2 目标

把经过真机验证的流程固化为**插件**：

1. `nuttx-debugmon-unlock` —— DebugMonitor 解锁（含失败自恢复、幂等）。
2. `nuttx-breakpoint` —— 用热补丁模拟软件断点：目标线程暂停在指定函数，主机查现场后放行。
3. `func-profiler` —— 函数级性能剖析：cycle 消耗 + I/D cache miss，一次注入同时测量，
   预留 ARM 通用寄存器（DWT/PMU）扩展位，未来长成分析工具包。

### 1.3 第一阶段约束

| 约束 | 说明 |
|---|---|
| 仅 CLI | 新增 `fpbinject plugin` 子命令族；不做 Web UI、不改前端 |
| AI 友好 | 全程序化接口：机器可读的参数 schema、单一 JSON 结果、确定性错误码、无交互提示 |
| 不改固件 | 三个插件全部基于现有 fl 协议与热补丁机制 |
| 不改 server | 第一阶段插件在 CLI 进程内运行，经现有 HTTP API 访问设备（见 §3 的取舍） |
| 逻辑单份 | 插件只用 Python `Client` SDK，不做 JS 移植，避免双轨 |

### 1.4 非目标

- 不做声明式 DSL（流程里有循环、条件、恢复，YAML 步骤表表达不了，最终会退化成在 YAML 里写代码）。
- 不做插件市场/在线安装；第一阶段只有内置目录 + 本地目录。
- 不替代 quick-commands（UI 轻量宏），两者并存。

## 2. 真机可行性结论（设计依据）

三个插件均已在 Cortex-M55（Armv8.1-M，FPB v2）+ NuttX 12.x 真机验证，921600 baud，
server 代理模式。关键实测与踩坑：

| # | 结论 | 对设计的强制约束 |
|---|---|---|
| 1 | TEE 解锁全流程 6–8 s，幂等（重复执行 `0x1 -> 0x1`），重启失效 | 解锁插件必须可重复执行；恢复路径内置 |
| 2 | 解锁后 inject 约 1.4 s 成功；未解锁时报 `DebugMonitor init failed` 且不占槽位 | 解锁结果用无副作用探针注入验证，而不是只看寄存器写回显 |
| 3 | 断点暂停期间，主机 exec 约 0.05 s 正常响应 | 断点目标必须是**非控制台任务**调用的函数（见 §6.2） |
| 4 | **线程暂停在补丁代码内时执行 unpatch → 设备 panic 重启**（真机复现，fault 落在补丁堆区） | 硬安全不变量：卸载前必须先放行并确认线程离开补丁（§6.2） |
| 5 | nsh 内建 `cmd_*` 真实签名是 `(vtbl, argc, argv)` 三参；按两参透传 → 原函数解引用垃圾指针 panic | 包装补丁签名必须从 ELF/DWARF 解析，禁止猜测（§6.2） |
| 6 | 该 NuttX 移植的 `fl` 总是进交互循环；`exec "fl -c X"` 会挂死 flexec → 看门狗复位 | 插件禁止经 exec 嵌套启动 fl；触发走 exec 普通 nsh 命令或主机 raw 事务（§5.4） |
| 7 | **M55 PMU 事件计数器是 16 位**（写 `0x12345678` 只读回 `0x5678`）；高速事件在两次主机读取之间绕回，读值似随机 | cache 计数必须用包装补丁入口/出口差值法，不能主机读前后差值（§6.3） |
| 8 | DWT_CYCCNT 为 32 位且固件已使能；合并补丁实测 5 次调用：cycle 平均 37371（min 35520 / max 43719），I-miss 平均 ≈418，D-miss 平均 ≈80 | cycle + cache 合并为一个包装补丁可行且省槽位（§6.3） |
| 9 | Arm PMU 未被固件使用（CTRL=0、CNTENSET=0）；配置后需恢复原状 | 插件退出时恢复 DWT/PMU 现场（§6.3） |
| 10 | 包装补丁每次调 ORIG 后自己 `fpb_enable_patch(...,1)` 重新开槽——主机单发 `fl enable 0` 会被补丁立刻覆盖回去，高频目标永远停不下来 | 安全卸载用补丁内 **stop 标志**门控（§5.6），不能只靠 fl enable |
| 11 | null-ORIG 校准包装替换了 `fl_cmd_ping` 的响应体，ping 不再打印 `[FLOK]/[FLEND]` | 校准触发用 `fl_oneshot(expect_reply=False)`，以 `[FLEXIT]` 退出标记为准（§6.3） |
| 12 | 一次性 trigger 诱发的首次命中可能早于 wait 开始；公告已在环形缓冲里 | trigger 在等公告**之前**执行；断点公告带 slot 号并先搜 backlog（§6.2） |
| 13 | DWT PCSR 采样值恒定（DWT_CTRL.NOTRCPKT=1）；ITM/ETM DEVARCH=0 | PC 直方图/SWO trace 不可用；dwt-sampler 只做计数器采样（§6.4） |
| 14 | 主机 mem-write 使能新 MPU 区即 fault/重启（无 DSB/ISB+中断屏蔽，许可型 RW 亦然） | MPU 更新必须经注入式编程器在受控上下文完成（§6.5） |
| 15 | 守护 NULL 页（addr 0）fault 本器件；no-access 覆盖向量表挡中断取指 | mpu-guard 拒绝危险地址，force 才放行；只选空闲 MPU 区（§6.5） |

## 3. 总体架构

### 3.1 执行位置：第一阶段在 CLI 进程内

```mermaid
flowchart LR
    subgraph HOST["主机"]
        AI["AI / 脚本 / 人"] -->|"fpbinject plugin run ..."| CLI["CLI 进程<br/>插件运行时 + 插件代码"]
        CLI -->|Client SDK / HTTP| SRV["fpbinject-server<br/>（不改动）"]
    end
    SRV <-->|串口| DEV["设备 fl / FPB / DWT / PMU"]
```

取舍：

- **CLI 进程内运行**：零 server 改动；插件就是普通 Python 包，随 CLI 分发；AI 通过
  CLI/SDK 调用，输出契约与现有子命令一致；插件崩溃不影响常驻 server。
- 代价：裸串口流程（解锁进 `cu`）的**排他性无法由 server 强制**，第一阶段靠约定 +
  运行前检查（§5.5）；第二阶段给 server 加 raw-session API 后可强制（§9）。
- 插件 API 只依赖 `Client` 抽象，不依赖 CLI 进程本身；未来要把执行搬进 server
  （Web UI 阶段）只需换宿主，插件代码不动。

### 3.2 插件目录 layout

```
plugins/
  nuttx-debugmon-unlock/
    plugin.json        # 元数据 + 参数 schema + 能力/风险声明
    plugin.py          # 入口 run(ctx, params) -> dict
    tests/             # mock 设备单测
  nuttx-breakpoint/
    plugin.json
    plugin.py
    templates/wrap_pause.c.in
    tests/
  func-profiler/
    plugin.json
    plugin.py
    counters.py        # 计数器源抽象（DWT / PMU）
    templates/wrap_prof.c.in
    tests/
```

发现顺序（同名时后者覆盖前者，并打 warning）：

1. 内置：包内 `fpbinject/plugins/`（随 wheel 分发，pyproject 显式列包 + package-data 带模板）。
2. 用户：`~/.fpbinject/plugins/`。
3. 工程：`<cwd>/.fpbinject/plugins/`。

### 3.3 与现有代码的接线

| 位置 | 改动 |
|---|---|
| `cli/commands_plugin.py`（新增） | `PluginCommandsMixin`：`plugin list / describe / run`；沿用 `commands_diag.py` 的搬移先例，避免 `fpb_cli.py` 超行数上限 |
| `cli/fpb_cli.py` | `FPBCLI` 增加一个 mixin 基类 |
| `plugins_runtime/`（新增包内模块） | 发现、manifest 校验、ctx 构造、结果/退出码契约 |
| `client.py` | 不改签名；插件只用现有公开方法 |
| server / 前端 / 固件 | 第一阶段零改动 |

## 4. 插件契约

### 4.1 manifest（plugin.json）

实现决策：用 JSON 而非 YAML——运行时零新增依赖（PyYAML 不在现有依赖表里），
且对 AI 调用方同样机器可读。字段与语义不变：

```json
{
  "name": "func-profiler",
  "version": 1,
  "description": "Per-function cycle and cache-miss profiling via DWT/PMU",
  "params": {
    "target":   {"type": "string", "required": true, "help": "function name or name@0xADDR"},
    "metrics":  {"type": "string", "default": "cycles,icache-miss,dcache-miss"},
    "calls":    {"type": "integer", "default": 0, "help": "stop after N hits (0 = use duration)"},
    "duration": {"type": "number", "default": 10.0},
    "trigger":  {"type": "string", "default": "", "help": "nsh command run via exec to provoke hits"},
    "report":   {"type": "string", "default": "mem", "help": "mem | once | each"}
  },
  "capabilities": ["inject", "exec", "mem-read", "mem-write", "serial-read"],
  "risk": "inject",
  "platform": "any",
  "idempotent": false
}
```

`plugin describe <name>` 原样输出该 schema（JSON），AI 据此构造调用，无需读源码。

### 4.2 入口与运行时 ctx

```python
def run(ctx, params: dict) -> dict:
    ...
```

ctx 提供（全部是对 Client 的薄封装，插件不直接碰串口对象）：

| 成员 | 作用 |
|---|---|
| `ctx.client` | `fpbinject.Client`（代理模式） |
| `ctx.step(name, **kv)` | 进度事件 → stderr（JSON lines），stdout 保留给最终结果 |
| `ctx.rd32(addr)` / `ctx.wr32(addr, v)` | 小端 32 位读写，失败抛 `PluginError` |
| `ctx.resolve_symbol(name)` | 复用 inject 的消歧逻辑：多候选报错并列出，支持 `name@0xADDR` |
| `ctx.signature(func)` | 从 ELF/DWARF 取原型（现有 symbols 接口）；取不到返回 None |
| `ctx.serial_cursor()` / `ctx.wait_marker(regex, timeout)` | 游标 + 增量等待（服务端 grep 语义） |
| `ctx.inject(target, src)` / `ctx.safe_unpatch(slot, inside_addr, stop_addr)` | 注入；**安全卸载**（stop 门控 + inside 排水，见 §5.6，框架强制） |
| `ctx.check_abort()` | 协作式取消（Ctrl-C / `--timeout` 到期），插件长循环必须调用 |

### 4.3 结果与退出码（AI 契约）

stdout 输出**单个 JSON**：

```json
{
  "plugin": "func-profiler",
  "success": true,
  "elapsed_ms": 12345,
  "steps": [{"name": "inject", "ok": true, "slot": 0, "elapsed_ms": 1400}],
  "result": {"calls": 5, "cycles": {"total": 186856, "avg": 37371, "min": 35520, "max": 43719}},
  "error_code": "",
  "error": ""
}
```

- `success: false` → 进程退出 1（沿用现有 `had_failure` 约定）；参数错误退出 2。
- `error_code` 为稳定枚举：`bad_params` / `no_device` / `locked` / `ambiguous_symbol` /
  `no_signature` / `inject_failed` / `timeout` / `unsafe_state` / `device_error`。
- 进度在 stderr（JSON lines），AI 解析 stdout 不受干扰（与文件传输进度约定一致）。
- 无交互提示；高风险确认用显式 `--yes`（AI 必须显式传，缺省拒绝执行 raw-serial 类插件）。

### 4.4 CLI 形态

```bash
fpbinject plugin list                      # 名称/版本/风险/平台 一览（JSON）
fpbinject plugin describe func-profiler    # 完整参数 schema（JSON）
fpbinject plugin run nuttx-debugmon-unlock --yes
fpbinject plugin run func-profiler --target blink_cb --calls 20 --trigger "some_nsh_cmd"
fpbinject plugin run nuttx-breakpoint --action set --target blink_cb@0x08004120
```

`--param k=v` 通用透传作为备选；具名参数由 schema 自动生成。全局 `-s/--elf` 等照常生效。

## 5. 框架级机制

### 5.1 生命周期

```mermaid
flowchart TD
    A["发现 + manifest 校验"] --> B["参数校验（schema）"]
    B --> C["能力预检：info.ok / exec / 槽位 / 符号与签名"]
    C --> D["run(ctx, params)"]
    D --> E{"成功?"}
    E -->|是| F["清理（finally 契约）→ 结果 JSON"]
    E -->|否| G["清理 + 恢复现场 → error_code JSON → exit 1"]
```

清理契约：插件注册的清理动作（unpatch、恢复 PMU/DWT、删设备临时文件）由框架在
finally 中执行；插件异常退出也不把设备留在中间状态。`safe_unpatch` 的安全检查由框架
实现，插件无法绕过（§6.2）。

### 5.2 能力预检

按 manifest `capabilities` 逐项检查，失败给确定性错误码而不是半路失败：
`info.ok`、`exec enabled`、空闲槽位、目标符号唯一、（需要时）DWARF 签名可得、
（inject 类）DebugMonitor 就绪探测——探测失败提示先运行 `nuttx-debugmon-unlock`。

### 5.3 超时与取消

`--timeout`（整体）+ 插件内部步骤超时；Ctrl-C 触发协作式取消：置 abort 标志，
插件在循环里 `check_abort()`，框架随后走清理契约。禁止强杀自身进程把设备留在补丁暂停态。

### 5.6 安全卸载协议（stop 标志 + inside 排水）

真机发现（坑 #10）：标准包装在 ORIG 前后关/开自己的槽位，主机经 `fl enable 0`
关槽会被补丁下一次命中立刻覆盖。因此高频目标的可卸载门控必须做在补丁内部：

1. 包装内置 `stop` 标志（地址随首次命中公告）。主机卸载前置 `stop=1`。
2. 新命中检查 stop：走直通路径——关槽、调 ORIG、**不再开槽**、返回；
   直通调用仍计入 `inside`，排水不漏。一个调用周期内命中即停止。
3. 主机等 `inside==0` 持续 `grace` 秒（默认 0.3–0.5s）才 unpatch；
   等不到 → `unsafe_state` 拒绝卸载（断点会话保留可重试）。
4. 断点 remove 额外先写 `resume=1` 放行已暂停线程，再走 stop+排水。

`fl enable`（带 CRC，`crc16_update(0xFFFF, pack("<II", comp, enable))`）保留为
辅助手段，但对自开槽包装无效，不能单独依赖。

### 5.4 触发纪律（实测坑 #6）

- 插件**禁止** `exec "fl ..."`（该移植 fl 总进交互循环，flexec 挂死 → 看门狗复位）。
- 触发目标函数：`exec` 普通 nsh 命令 / 上传脚本后台执行（`sh /tmp/x.sh &` + 停止文件）。
- 需要 fl 命令时（如 ping 验证），用主机 raw 事务：`serial-send "fl -c X\r\n"` → 等回复 →
  `serial-send "q\r\n"` 等 `[FLEXIT]`；框架提供 `ctx.fl_oneshot(cmd)` 封装该序列。

### 5.5 裸串口排他（第一阶段限制）

解锁插件运行期间设备控制台被 `cu` 占用，任何其他写入者的字节都会污染 TEE 会话。
第一阶段 server 无强制锁，措施：

1. 运行前检查：`info` 确认无进行中的传输/注入；提示并要求 `--yes`。
2. 插件自身全程只用 `serial-send/serial-read`，不并发发帧命令。
3. 文档明示：运行期间暂停其他 exec/截屏/自动化客户端。
4. 第二阶段：server 增加 raw-session API（占用期间其他客户端收到 `busy(raw_session)`），
   插件切换过去后此限制消除（§9）。

## 6. 插件规格

### 6.1 nuttx-debugmon-unlock

固化已验证的解锁序列，幂等 + 自恢复：

```mermaid
sequenceDiagram
    participant P as 插件
    participant S as server(串口)
    participant D as 设备
    P->>S: 预检：无传输/注入进行中
    P->>S: serial-send "cu -l <tee_dev>\n"
    loop 每秒回车，最多 N 次
        P->>S: serial-send "\n" + serial-read
        S-->>P: 出现 "tee>" ?
    end
    P->>S: serial-send "mw <reg>=<val> 4\n"
    S-->>P: 写前写后回显（0x0 -> 0x1 或 0x1 -> 0x1）
    P->>S: Ctrl-C ×2 退出 cu
    P->>S: exec "echo ..." 确认通道恢复
    P->>P: 可选 --probe：无副作用注入+卸载，确认真解锁
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `tee_dev` | `/dev/ttyTEE` | TEE 控制台节点（平台参数） |
| `reg` / `val` | `0xE000EE04` / `1` | Armv8-M DAUTHCTRL，架构地址；平台可覆盖 |
| `prompt_retries` | 6 | 等 `tee>` 的回车重试次数 |
| `probe` | true | 用无副作用探针注入验证（比回显更可靠） |

要点：

- **失败恢复内置**：任何一步失败都执行 Ctrl-C ×2 + exec 确认，绝不把控制台留在 `cu`；
  恢复后返回 `error_code` 供重试。
- 幂等：已解锁时回显 `0x1 -> 0x1`，直接成功返回。
- 平台差异（控制台节点、寄存器）全部参数化；无 TEE 的平台若 debugmon 本就可用，
  预检探针成功即直接返回 `already_unlocked`。
- 风险级 `raw-serial`：必须 `--yes`。

### 6.2 nuttx-breakpoint

用热补丁模拟软件断点：包装补丁在目标函数入口暂停调用线程，主机查现场后放行。
debugmon 改栈上 PC 后补丁运行于线程模式，因此**其他任务（含 fl 控制台）不受影响**——
这是暂停期间主机仍能 exec/mem-read 的前提（实测 0.05 s 响应）。

#### 状态机

```mermaid
stateDiagram-v2
    [*] --> armed: set（解析签名→生成包装→inject）
    armed --> paused: 目标线程命中（paused=1，串口公告标志地址）
    paused --> paused: 主机 inspect（mem-read / exec，现有 CLI）
    paused --> resumed: resume（mem-write resume=1）
    armed --> resumed: 自动放行超时（补丁内置，防看门狗）
    resumed --> drained: 确认线程离开补丁（hits 稳定 + 静默期）
    drained --> [*]: remove（safe_unpatch）
    paused --> resumed: remove 先强制放行再走 drained
```

#### 硬安全不变量（框架强制，实测坑 #4/#5）

1. **禁止在线程位于补丁代码内时 unpatch。** `safe_unpatch` 流程：写 resume=1 →
   置 stop=1 门控新命中 → 等 `inside==0` 持续静默期 → 才 unpatch（§5.6）。
   违反即 panic（真机复现）。
2. **签名必须解析，不许猜。** 优先 DWARF 原型；nsh 内建 `cmd_*` 按 `(vtbl, argc, argv)`
   三参约定；两者都拿不到 → `no_signature` 拒绝，除非显式 `--signature` 提供。
3. **暂停循环必须让出 CPU**：模板内置 `usleep`（地址运行时从 ELF 解析），防饿死低优先级任务。
4. **自动放行超时**（默认 30 s，模板内置）：主机失联也不会永久挂住目标线程/喂狗任务。
5. **控制台目标警告**：目标若被 fl/nsh 控制台任务自身调用，暂停会锁死查现场通道；
   预检按符号归属给出警告，`--allow-console-target` 显式覆盖。
6. 高频/中断上下文目标：警告（每次命中进出 DebugMonitor 异常，实时性污染）。
7. **公告归属**：BPADDR 公告带 slot 号；wait/remove 先在近期 backlog 里按 slot
   搜索（目标可能在 set 与 wait 之间已命中），再等新输出。会话记录 server URL，
   跨 server 操作拒绝。

#### CLI 会话模型（离散子动作，AI 友好）

断点是长生命周期对象，用本地会话文件（`~/.fpbinject/bp-sessions/<id>.json`：
slot、标志地址、目标、状态）支撑离散命令，每条命令都是无交互的单一 JSON：

```bash
fpbinject plugin run nuttx-breakpoint --action set --target blink_cb [--auto-resume 30]
fpbinject plugin run nuttx-breakpoint --action wait --id <id> [--timeout 60]   # 等命中
fpbinject plugin run nuttx-breakpoint --action status --id <id>                # paused/hits/地址
# 查现场直接用现有 CLI：fpbinject mem-read ... / exec ...
fpbinject plugin run nuttx-breakpoint --action resume --id <id>
fpbinject plugin run nuttx-breakpoint --action remove --id <id>                # 先放行+drain 再卸载
```

包装模板要点：`paused/resume/hits` 为补丁内 static 变量（随补丁释放），首次命中经
`fl_println` 公告地址（主机据此读写）；放行后关槽调 ORIG、再开槽（标准防递归模式）。

### 6.3 func-profiler（cycle + cache 合并，ARM 分析工具包底座）

#### 为什么合并

- 机制同一：入口快照 → ORIG → 出口差值累加；签名解析/安全约束/触发全部复用。
- FPB 槽位只有 8 个：一个包装同测多指标，省槽位，且同一调用窗口的 cycle 与 miss 可互相解释。
- DWT（0xE0001000）与 PMU（0xE0003000）同属调试寄存器块，扩展只是加事件号。

#### 计数器源抽象（counters.py）

| 源 | 寄存器 | 宽度 | 适用 |
|---|---|---|---|
| `DwtCycleCounter` | DWT_CYCCNT `0xE0001004`（使能 DWT_CTRL bit0，RMW） | 32 位 | Cortex-M3/M4/M7/M33/M55 通用，`cycles` 默认源 |
| `PmuEventCounter` | EVCNTR `0xE0003000+4n`，EVTYPER `+0x400`，CNTENSET `+0xC00`，CTRL `+0xE04` | **16 位** | Armv8.1-M（M55 等），cache/stall/branch 事件 |
| `PmuChainCounter`（后续） | 偶奇计数器对 + CHAIN(0x1E) | 32 位 | 长窗口/高频事件 |

事件表（架构标准号，扩展即加行）：

| metric | 事件号 | 说明 |
|---|---|---|
| icache-miss | 0x01 | L1I_CACHE_REFILL |
| dcache-miss | 0x03 | L1D_CACHE_REFILL |
| dcache-access | 0x04 | L1D_CACHE（可算命中率） |
| icache-access | 0x14 | L1I_CACHE |
| branch-miss（后续） | 0x10 | BR_MIS_PRED |
| stall-frontend / stall-backend（后续） | 0x23 / 0x24 | STALL_FRONTEND / BACKEND |
| mem-access（后续） | 0x13 | MEM_ACCESS |

#### 测量方法（实测坑 #7/#8）

```mermaid
flowchart LR
    A["配置计数器<br/>EVTYPER+CTRL+CNTENSET<br/>DWT_CTRL bit0"] --> B["生成包装：入口快照 c0/i0/d0"]
    B --> C["关槽 → ORIG → 开槽"]
    C --> D["差值累加到补丁内 32 位 static<br/>cycles 32 位绕回安全<br/>PMU 差值 mod 65536"]
    D --> E["主机读统计：calls/total/avg/min/max"]
    E --> F["safe_unpatch + 恢复 DWT/PMU 原值"]
```

- **16 位约束**：PMU 事件差值按 mod 65536 计算；单次调用差值接近上限（>0xF000）时
  标记 `wrap_suspect`，建议 CHAIN 模式。禁止"主机读前后差值"测高速事件（两次读取间必绕回）。
- **开销校准**：debugmon 入口 + 包装自身有固定开销。`--calibrate` 先注入 null-ORIG
  空包装测基线，结果中单列 `overhead_estimate`；默认不校准但在结果中注明开销未扣除。
  校准目标固定为已知安全的 `fl_cmd_ping`；null-ORIG 替换了响应体，触发用
  `fl_oneshot("ping", expect_reply=False)`（等 `[FLEXIT]`，不等 `[FLEND]`）。
  真机实测开销基线约 700 cycles 量级。
- **归因声明**：PMU/DWT 为核级计数，ORIG 期间被抢占会计入他人事件；结果附注，
  建议看 min/中位数而非单次 max。
- 运行模式：`--calls N`（等 N 次自然命中）或 `--duration T`；`--trigger` 经 exec 发
  普通 nsh 命令诱发命中（遵守 §5.4 纪律）。**trigger 在等待首次公告之前执行**
  （首次命中往往就靠它诱发；游标在 inject 前取好，早到的公告不会漏）。
- **输出模式（防高频函数刷屏）**：`--report mem`（默认）除首次命中的一行地址公告外
  零串口打印，主机全程 mem-read 取数；`--report once` 由主机置标志位、补丁在下一次
  命中时打印一次统计后自清标志；`--report each` 保留每次命中打印一行（仅供低频函数，
  文档注明刷屏风险）。
- 退出恢复：记录并恢复 DWT_CTRL / PMU CTRL / CNTENSET / EVTYPER 原值（实测固件未用
  Arm PMU，但插件不得假设）。

#### 实测样例（Cortex-M55，fl_cmd_ping，5 次调用）

```json
{"calls": 5,
 "cycles": {"total": 186856, "avg": 37371, "min": 35520, "max": 43719},
 "icache_miss": {"total": 2089, "avg": 417.8},
 "dcache_miss": {"total": 400, "avg": 80.0}}
```

min/max 直接暴露调用抖动（UART 等待/抢占），是剖析器应给的数据。

### 6.4 dwt-sampler（DWT 剖析计数器窗口采样）

系统级开销分解：使能 DWT 的 8 位事件计数器（CPI/EXC/SLEEP/LSU/FOLD），在窗口内
周期排空累加，并用 32 位 CYCCNT 给出精确的窗口周期数。

- **实测可用**：使能 DWT_CTRL 对应 EVTENA 位后计数器确实运行；CPI/EXC/SLEEP/LSU/FOLD
  分别量化中断占用、异常进出开销、睡眠、LSU 停顿、折叠指令。
- **8 位约束**：计数器 8 位，高速事件在主机两次读取间绕回；差值按 mod 256 累加，
  大差值（>0xF0）记 `wrap_suspect`，总数为下界。缩短 `poll_interval` 减少丢失。
- **PCSR 不可用**：本器件 DWT_CTRL.NOTRCPKT=1，PC 采样值恒定 → **不做 PC 直方图**，
  本插件是计数器采样器。热点定位仍用 func-profiler 逐函数精测。
- 退出恢复 DWT_CTRL 原值；`window_cycles` 来自 CYCCNT，绕回安全。

### 6.5 mpu-guard（注入式 MPU 守护区）

临时装一个 MPU 守护区（no-access/read-only），把静默内存写坏变成显式 MemManage
fault，配合故障解码定位。

- **必须经注入式编程器**（实测硬约束）：主机 mem-write 改 MPU_RNR/RBAR/RASR 无
  DSB/ISB、无中断屏蔽，**使能新区即 fault/重启**（许可型 RW 也一样）。因此真正的
  寄存器更新放在注入到 `fl_cmd_ping` 的编程器包装里：`mrs PRIMASK → cpsid i →
  写 RNR/RBAR/RASR → dsb → isb → msr PRIMASK`。主机经 mailbox（mem-write）传
  op/region/rbar/rasr，`fl_oneshot("ping")` 触发，读 `done` 确认。
- **占用盘点**（用户强调）：MPU 被固件 actively 使用（实测 0–5 占用、6–15 空闲）。
  install 扫描每区 RASR.ENABLE，**只选空闲区**，绝不覆盖在用区；RNR 存/恢复。
- **危险地址防护**（实测）：守护 NULL 页（addr 0）会 fault 本器件；no-access 守护
  覆盖向量表（VTOR）会挡中断取指 → 均拒绝，`force=true` 才放行。
- **会话模型**：编程器在会话期内保持注入；remove 经 mailbox 置 RASR=0 禁用区，
  再 stop+inside 排水卸载编程器。守护命中会 fault（可能 panic 重启），会话可能消失，
  需配合 fault-decoder 事后解码。
- 真机验收：read-write 守护 @VTOR RAM 安装→status→remove 全链路，设备存活、区恢复、
  编程器卸载、slots 归零。

## 7. AI 使用设计

AI 的典型调用序列（全部无交互、单一 JSON、确定性错误码）：

```bash
fpbinject plugin list                                   # 发现能力
fpbinject plugin describe nuttx-debugmon-unlock         # 读参数 schema
fpbinject plugin run nuttx-debugmon-unlock --yes        # 前置解锁（幂等，可无条件先跑）
fpbinject plugin run func-profiler --target blink_cb --calls 20
fpbinject plugin run nuttx-breakpoint --action set --target blink_cb
fpbinject plugin run nuttx-breakpoint --action wait --id bp-1 --timeout 60
fpbinject mem-read 0x20001000 16 --fmt hex              # 暂停中查现场（现有 CLI）
fpbinject plugin run nuttx-breakpoint --action resume --id bp-1
fpbinject plugin run nuttx-breakpoint --action remove --id bp-1
```

约定：

- `error_code` 枚举稳定，AI 可程序化分支（如 `locked` → 先跑 unlock；`ambiguous_symbol`
  → 读 candidates 用 `name@0xADDR` 重试）。
- 失败结果也带 `steps`（已完成到哪一步、设备当前状态），AI 可决定重试或清理。
- 插件幂等性声明进 manifest（`idempotent: true`），AI 可安全重跑。
- SDK 对等入口：`fpbinject.plugins.run(name, params, client=...)`，供进程内脚本使用。

## 8. 安全与信任

- 插件是宿主机上的任意 Python，信任级别等同 CLI 本身：内置插件随包评审；用户/工程
  目录插件首次运行需 `--yes` 确认来源；不做自动加载执行。
- 风险分级进 manifest：`raw-serial`（解锁）与 `inject`（断点/剖析）必须显式 `--yes`。
- 远程 server 场景沿用现有 token 鉴权与 Host/Origin 防护，插件不新增网络面。
- 公开仓库内容脱敏：插件代码/文档/测试不出现产品名、真实符号地址、本机路径；
  平台事实（控制台节点、寄存器覆盖值）放本地参数/配置，不进仓库。

## 9. 测试与验收

| 层 | 内容 |
|---|---|
| 单测 | mock Client/设备（复用现有 mock 固件设施）：manifest 校验、参数校验、解锁状态机（含各失败分支的恢复）、断点安全不变量（模拟"暂停中 remove"必须拒绝）、profiler 差值/绕回/统计 |
| 变异检查 | 按仓库惯例：关掉安全检查（如 safe_unpatch 的 drain 检查）后对应测试必须失败 |
| 覆盖率 | 计入后端门槛（当前 91%），新增模块不拉低 |
| CI | pre-push 钩子全量；插件模板 .c.in 不进固件覆盖率，用主机侧编译校验 |
| 真机验收 | 通用清单：解锁幂等/重启后重跑；断点 set→wait→inspect→resume→remove 全链路 + 自动放行；profiler 对已知函数出数且卸载后 DWT/PMU 复原 |

## 10. 里程碑

| 阶段 | 内容 | 出口准则 |
|---|---|---|
| M1 | 框架（发现/manifest/ctx/结果契约/CLI 子命令）+ `nuttx-debugmon-unlock` | mock 单测 + 真机解锁/恢复/幂等通过 |
| M2 | `func-profiler`（cycles + icache/dcache，校准与恢复） | 真机对已知函数出数，与手工包装结果一致 |
| M3 | `nuttx-breakpoint`（会话模型 + 安全不变量） | 真机全链路 + 自动放行 + 暂停中 remove 被拒 |
| M4 | `dwt-sampler`（DWT 计数器窗口采样）+ `mpu-guard`（注入式 MPU 守护） | 真机采样出数 / 守护区安装-移除全链路且设备存活 |
| M5（后续，另立项） | server raw-session 排他 API；Web UI 面板；`fault-decoder`、`data-watch`（需固件 fl 命令）、reboot-recover、lvctl-sync、transfer-verify；PMU/MVE 事件扩展 | — |

## 附录 A：寄存器速查（架构公开信息）

| 块 | 基址 | 关键偏移 |
|---|---|---|
| DWT | 0xE0001000 | CTRL bit0=CYCCNTENA；CYCCNT +0x04（32 位） |
| DWT 剖析计数器 | 0xE0001008..0x18 | CPICNT/EXCCNT/SLEEPCNT/LSUCNT/FOLDCNT（**8 位**）；CTRL bit17-21 使能；PCSR +0x1C（本器件不可用） |
| DWT 比较器 | 0xE0001020+16n | COMP/MASK/FUNCTION（8 个，实测全空闲）；data-watch 需经固件 up_debugpoint_add 注册 |
| PMU（Armv8.1-M） | 0xE0003000 | EVCNTR +0x000+4n（**16 位**）；CCNTR +0x07C（32 位）；EVTYPER +0x400+4n；CNTENSET +0xC00 / CNTENCLR +0xC20；OVSCLR +0xC80；TYPE +0xE00；CTRL +0xE04（bit0 EN，bit1 事件计数复位，bit2 周期计数复位） |
| FPB | 0xE0002000 | 见 `fpb_regs.h` |
| DAUTHCTRL | 0xE000EE04 | 安全侧写 1 解锁调试访问（平台相关） |
| MPU | 0xE000ED90 | TYPE +0x00（DREGION[15:8]）；CTRL +0x04；RNR +0x08；RBAR +0x0C；RASR +0x10（EN bit0，SIZE[5:1]，AP[26:24]，XN bit28）；更新需 DSB/ISB+中断屏蔽 |
| SCB 故障 | 0xE000ED28 | CFSR +0x00；HFSR +0x04；MMFAR +0x0C；BFAR +0x10；VTOR 0xE000ED08（向量表基址，守护需避开） |
| 不可用 | — | ITM/ETM（DEVARCH=0，无 SWO/指令 trace）；SAU（TYPE=0）；DAUTHSTATUS 非安全侧读 0 |

CMSIS 定义参考：`core_cm55.h` 的 `PMU_Type` / `pmu_armv8.h` 事件表（芯片厂商 SDK 内）。

## 附录 B：可行性测试中的事故记录（设计约束的来源）

1. 两次设备 panic 重启均由测试代码缺陷触发：暂停中 unpatch（坑 #4）、签名两参透传
   （坑 #5）；每次经解锁流程恢复。→ 成为 §6.2 硬不变量。
2. `exec "fl -c ping"` 挂死 flexec 触发看门狗复位（坑 #6）。→ 成为 §5.4 触发纪律。
3. 恢复 server worker 时误连到其他串口节点，立即切回；多设备环境下插件必须显式
   绑定 server/串口，禁止自动发现兜底。→ 能力预检包含 server 身份确认。

## 附录 C：真机使用反馈（插件系统实测，脱敏）

测试对象：fpbinject 1.6.14a1 内置的 5 个插件（`nuttx-debugmon-unlock`、`nuttx-breakpoint`、
`func-profiler`、`dwt-sampler`、`mpu-guard`），目标为 NuttX / Armv8-M（FPB v2，8 槽位），
921600 baud，server 代理模式。以下只记录通用行为与可复现问题，不含具体产品与主机环境信息。

### C.1 覆盖与结论

| 插件 | 实测覆盖 | 结果 |
|---|---|---|
| 框架 | `plugin list` / `describe` / `run`、参数校验、`--yes` 门控、`--quiet`、退出码 | 通过；未知插件 `unknown_plugin`、未知参数 `bad_params` 均列出 `result.known`；高风险插件缺 `--yes` 返回 `confirmation_required` 且不碰设备（`elapsed_ms=0`）；`--quiet` 时 stdout 为单个 JSON，进度 JSON lines 在 stderr |
| `nuttx-debugmon-unlock` | 冷启动解锁、重复执行幂等、`--probe false`、重启后重跑 | 冷启动 `reg 0x0 -> 0x1`、`probe_verified=true`（约 9.5 s）；幂等返回 `already_unlocked=true`（约 5.3 s）；`--probe false` 约 3.7 s。**重启后有一次 `no_prompt` 失败**（见 C.2.5） |
| `dwt-sampler` | `duration` 1/2/3 s、全部与子集 `metrics`、`trigger`、`poll_interval` 0.02/0.05/0.1 | 通过；`window_cycles`、各计数、`wrap_suspect` 与 `notes` 正常 |
| `func-profiler` | 显式签名 + `calibrate=true` + `trigger`；高频目标 `cycles`；`calls=N`；`report=mem/once/each` | 基本通过；出数稳定、结束自动卸载正常。**自动签名不可用**、**多指标公告解析偶发 `KeyError`**（见 C.2.3、C.2.4） |
| `nuttx-breakpoint` | `set` / `wait` / `status` / `resume` / `remove` / `list`；`auto_resume`；`fl_cmd_*` 护栏；高频目标暂停 | 基本通过；`auto_resume` 生效、暂停期间主机 `exec` 正常。**控制台调用函数未护栏**、**高频目标 remove 竞态**、**陈旧会话**（见 C.2.1、C.2.2、C.2.6） |
| `mpu-guard` | `inventory` / `install` / `status` / `list` / `remove`；危险地址与参数护栏 | 全部通过；安装到空闲区（6 号）、`status` 读回 RASR 与故障标志、移除后区恢复空闲、槽位恢复；NULL 页 / 向量表 no-access / 未对齐 / 非 2 次幂 / 已占用区五类护栏均返回正确错误码 |

通用体验良好的点：

- 所有子动作都是单命令 + 单一 JSON 结果，步骤事件在 stderr，适合脚本/AI 消费；错误码稳定。
- 失败路径基本都能自动清理（`func-profiler` 公告解析异常时仍完成了 unpatch；`mpu-guard` 校验失败不注入）。
- `nuttx-breakpoint` 的 `auto_resume` 确实生效：设 `auto_resume=3`，不手动 `resume` 时 `hits` 在约 3 s 后自动增加（1→2→4），目标线程不会永久挂住。
- `mpu-guard` 只选空闲区、拒绝覆盖在用区，移除后原区恢复，符合设计。

### C.2 问题与建议（按影响排序）

#### C.2.1 断点控制台目标护栏只按 `fl_cmd_*` 名字判断，会漏掉其他被控制台任务调用的函数

- 现象：对控制台输出函数（串口输出路径上的函数）下断点后，`fl` 任务打印命令回复时命中并暂停，
  检查通道随之不可用，后续 `wait/status/resume/remove` 全部报 `no_device`，设备失联（只能重启）。
- 原因：护栏只检查目标名是否以 `fl_cmd_` 开头；控制台任务实际会调用更多通用函数（如字符输出、
  `printf` 路径、锁/内存分配等），这些名字不在护栏内。
- 建议：
  - 扩展护栏判定：对"任何可能被控制台/fl 任务调用的通用函数"给出强警告或默认拒绝；
    至少把控制台输出/锁/内存分配类常见符号纳入黑名单，或允许用户配置 `deny_targets`。
  - 在 `set` 阶段就做一次"命中自检"风险提示（例如检查 `paused` 标志能否被主机读回）。
  - 文档中明确：对控制台任务可达的函数下断点属于高风险操作。

#### C.2.2 高频目标 `resume` 后立即 `remove` 存在竞态，可能永久卡在 `unsafe_state`

- 复现：对约 160 次/秒的 UI 刷新函数 `set` → `wait`（命中暂停）→ `resume` → `remove`。
  高频函数在 `resume` 后立刻再次命中；此时 `_remove` 先写 `resume=1`，随后 `safe_unpatch`
  才写 `stop=1`，中间窗口让线程重新进入暂停循环并把 `resume` 清零，最终标志为
  `paused=1, resume=0, stop=1, inside=1`，`safe_unpatch` 等 `inside==0` 超时（15 s），
  返回 `unsafe_state: A thread may still be inside the patch; refusing to unpatch`。
- 绕过：手动 `mem-write` 把 `resume` 写 1 放行线程，再执行 `remove` 即成功。
- 建议：
  - `_remove` 先写 `stop=1` 再写 `resume=1`（或两者同一次写），避免"先放行、后门控"的窗口；
  - `safe_unpatch` 的 drain 循环里周期性重写 `resume=1`（或在超时前再放行一次），
    保证线程不会停在暂停循环里；
  - 在返回 `unsafe_state` 时附上当前标志值（paused/resume/stop/inside），方便诊断与自动恢复。

#### C.2.3 `func-profiler` 对 `PFADDR` 公告只读一次、无完整性校验，长公告行会被截断并抛裸 `KeyError`

- 现象：目标为高频函数且启用 3 个 metrics 时，注入后立即读串口，`announced` 里的地址出现半截
  （例如某个 `dmin` 只有部分 hex 字符），随后解析直接 `addrs['n']` 抛 `KeyError: 'n'`，
  以 `plugin_error` 返回（没有确定性 `error_code`）。把 `metrics` 减为 `cycles` 后公告行变短，
  连续两次稳定通过。
- 原因：公告行较长时可能尚未完整到达，或被其它日志行穿插；解析前没有检查必需键齐全。
- 建议：
  - 公告读取使用"等待整行/正则匹配到行尾 + 重试"，并校验 `cyc/cycmin/cycmax/n/inside/pflag/wrap/stop`
    等必需键齐全后再继续；缺键时按可重试错误处理（例如 `timeout` / `device_error`），
    不要泄漏 Python 异常为 `plugin_error`。
  - 可考虑分多行打印公告或缩短字段名，降低被截断概率。

#### C.2.4 `func-profiler` 自动签名不可用（与 `signature` 子命令返回内容有关）

- 现象：对普通函数不传 `--signature` 时返回 `no_signature`；而 `fpbinject signature <elf> <func>`
  返回的 `signature` 字段是**符号名**（例如函数名本身），不是 C 原型，因此自动解析无法工作。
- 影响：几乎必须手写 `--signature`，与 `plugin describe` 中"otherwise DWARF, then cmd_*/fl_cmd_* name
  conventions"的预期不一致。
- 建议：修正 `signature` 子命令/后端的原型提取（DWARF 或反汇编启发式），或在文档中明确
  "DWARF 不可用时必须显式提供 `--signature`"，并在 `no_signature` 错误信息中给出可直接复制的示例。

#### C.2.5 `nuttx-debugmon-unlock` 重启后偶发 `no_prompt`

- 现象：设备重启后第一次运行插件，等待 `tee>` 超时（约 15.7 s），返回
  `no_prompt: No tee> prompt; is another client writing the serial, or is the TEE console absent?`；
  随后手动 `serial-send "cu -l /dev/ttyTEE"` 等待约 2 s 即出现 `tee>` 提示符，手动写寄存器成功。
  同一环境下此前也出现过一次同类失败。
- 可能原因：重启后控制台仍在输出/初始化，`cu` 进入或提示符出现晚于插件的重试窗口；
  重试次数（默认 6）和固定 1 s 间隔对慢启动场景偏紧。
- 建议：增加 `prompt_retries` 默认值或改为指数退避；在发送 `cu` 前先探测控制台提示符/静默期；
  失败信息里附上最后一次 `serial-read` 尾部片段，便于判断是"还在启动"还是"被其他客户端污染"。

#### C.2.6 `nuttx-breakpoint list` 显示陈旧会话

- 现象：多次测试（含失败 remove 与设备重启）后，`action=list` 仍列出历史会话文件，
  其 `slot` 早已被卸载或设备已重启，`state` 仍显示 `paused`/`armed`。
- 建议：`list` 时结合 `info` 校验槽位是否仍被对应目标占用（或至少标 `stale: true`），
  或在会话文件里记录设备重启标记（`device_build_time`/boot id），重启后自动判定失效。

#### C.2.7 只读 HOME 下默认会话目录直接失败，错误码为 `plugin_error`

- 现象：`nuttx-breakpoint`/`mpu-guard` 默认把会话写到 `~/.fpbinject/...`，在 HOME 只读的环境下
  直接抛 `OSError: [Errno 30] Read-only file system`，以 `plugin_error` 返回（且 `nuttx-breakpoint`
  在 `set` 阶段已经注入补丁后才失败；本次自动清理正常，`active_slots` 归零）。
- 建议：会话目录创建失败时回退到临时目录并给出警告，或在预检阶段就报确定性错误码；
  文档中明确 `--session_dir` 参数。

#### C.2.8 断点暂停与目标系统软件看门狗

- 现象：对负责喂软件看门狗的 UI 线程函数下断点并暂停后，目标系统在约 20 s 后自行 PANIC
  （看门狗回调位于工作队列，与被暂停线程无关，属于目标系统的保护机制）。
- 说明：这不是插件缺陷，但会影响"暂停时长"的安全边界。
- 建议：在 `nuttx-breakpoint` 文档/`plugin describe` 中提示：若目标线程参与喂看门狗/心跳，
  暂停时间必须小于看门狗超时，或需先临时禁用看门狗；可考虑增加 `--max-pause` 上限提示或
  在 `set` 时要求显式确认。

#### C.2.9 其它小项

- `calls=N` 的语义是"首次轮询到 `n >= N` 即停"，高频目标会明显超调（实测 50→52、30→65、5→19）；
  `report=once` 时 `PFSTAT` 行里的 `n` 与最终 `result.calls` 也不一致（31 vs 65）。
  建议文档写明"至少 N 次"，或在补丁内按精确命中数停止。
- `dwt-sampler` 的 `poll_interval` 是尽力而为：受主机 `mem-read` 往返限制，实际采样周期远大于
  设定值（0.02 s 实测约 28 ms/样本，0.1 s 实测约 120 ms/样本），且高频计数会出现
  `wrap_suspect`；建议在结果中给出实际 `samples / duration` 并提示这是有效采样周期。
- `nuttx-breakpoint` 与 `mpu-guard` 的只读动作（`list`/`status`/`inventory`）也要求 `--yes`，
  因为风险按插件整体声明；对自动化调用略繁琐，可考虑按 action 细化风险。
- `mpu-guard status` 在 `memmanage_fault=false` 时仍返回非零的 `mmfar`/`bfar`（历史值），
  容易误读；建议注明以 fault 标志位为准，或在无故障时返回 null。
- `auto_resume` 生效后补丁仍保持 armed，目标会周期性再次命中并暂停（这是预期行为），
  建议文档说明"自动放行不等于关闭断点"。
- 文档 §3.2 的目录 layout 写的是 `plugin.yaml`，实际实现为 `plugin.json`（§4.1 已写 JSON），
  建议统一。
- `--quiet` 与 `--yes`、具名参数的组合基本可用；`plugin run` 的步骤事件输出到 stderr、
  最终 JSON 到 stdout 与设计一致。

## 附录 D：针对附录 C 的整改（已实现）

| 反馈 | 整改 |
|---|---|
| C.2.1 控制台护栏只查 `fl_cmd_*` | 扩展为控制台可达符号黑名单（输出/锁/内存分配族），新增 `deny_targets` 参数可追加；`allow_console_target` 仍可覆盖；命中给 `pattern` 提示 |
| C.2.2 高频 resume→remove 竞态 | `_remove` 先写 `stop=1` 门控新命中，再经 `safe_unpatch` 的 `release_addr` 在 drain 期间周期重写 `resume=1`；`unsafe_state` 附 `paused/resume/stop/inside` 快照 |
| C.2.3 PFADDR 截断抛 KeyError | 新增 `_read_announcement`：只接受换行结束且必需键齐全的公告行，重试到超时，返回确定性 `timeout`（不再泄漏 Python 异常） |
| C.2.4 自动签名不可用 | `no_signature` 错误说明 DWARF 缺失原因并给可复制的 `--signature` 示例；文档明确无 DWARF 时必须显式签名 |
| C.2.5 重启后 no_prompt | 回归还暴露另一根因：设备停在 `fl>` 交互循环时 `cu`（nsh 命令）被忽略。unlock 进 `cu` 前先发 `q` 等 `[FLEXIT]` 回到 nsh；另 `prompt_retries` 默认 6→10、进 `cu` 前静默 0.5 s、重试指数退避（0.5→3 s）、`no_prompt` 附最近串口尾部 |
| C.2.6 list 陈旧会话 | 会话记录 `device_build_time`；`list` 结合 `info` 校验重启/槽位占用，标 `stale`（设备不可达时为 null） |
| C.2.7 只读 HOME 会话目录 | `_ensure_dir` 在注入前预检写权限，失败回退临时目录并告警（断点/MPU 均如此） |
| C.2.8 暂停与软件看门狗 | `auto_resume` help 与文档明确：暂停须短于被暂停线程所喂看门狗超时；自动放行≠关闭断点 |
| C.2.9 calls 超调 | 结果 notes 注明 calls 为"至少 N"，report=once 的 PFSTAT n 可能与 result.calls 不同 |
| C.2.9 dwt 采样周期 | 结果新增 `effective_poll_interval`（duration/samples）并注明 poll_interval 为尽力而为 |
| C.2.9 只读 action 需 --yes | manifest 新增 `readonly_actions`，runner 对只读 action 免 `--yes`（断点 list/status；MPU inventory/list/status） |
| C.2.9 mpu status 历史 mmfar/bfar | 无对应故障标志时 `mmfar`/`bfar` 返回 null |
| C.2.9 layout plugin.yaml | §3.2 目录 layout 统一为 `plugin.json` |
