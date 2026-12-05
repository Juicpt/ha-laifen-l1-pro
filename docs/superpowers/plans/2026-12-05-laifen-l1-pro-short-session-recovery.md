# FL71 Short Session Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让两种 FL71 短连模式在首次握手出现暂时故障时有一次恢复机会，并在原 HA 实例验证 App 接管、连续回读和自动化。

**Architecture:** `LampClient` 在现有串行事务内用同一个期限管理短连会话。只读型号握手确认 ATT 就绪，握手恢复和现有的定时列表核对共享一次补连机会。HA 平台沿用现有实体、调度和缓存更新入口。

**Tech Stack:** Home Assistant Core `2026.12.0`、Python `3.14.10`、uv、HA Bluetooth、Bleak `3.0.2`、bleak-retry-connector `4.7.1`、unittest。

**Spec:** [FL71 短连恢复设计](../specs/2026-12-05-laifen-l1-pro-short-session-recovery-design.md)

## Global Constraints

- 用单调时钟实现共用的 18 秒。时间从短连事务第一次准备建连开始，包括连接、订阅、型号握手和补连。到期仍完成有界清理，读写操作本身沿用各自的超时。
- 以插件发起的新会话计算补连次数。原会话释放后最多补连一次，与现有定时动作的只读核对共用。写入只发送一次，旧回调不能跨会话更新状态，失败保留最后实际确认的状态。
- 已登记 FL71 暂缺特征可补连。新设备探测缺少特征、服务或能力不符合以及型号错误沿用原错误类别。建连阶段已由 HA Bluetooth 和 Bleak 处理重试。
- 持续连接仍是默认模式。两个短连模式保留现有实体 ID、选项、串行入口和按间隔调度。软件验证、真机验证与恢复均记录在本计划。
- 每阶段暂存前核对 `git status --short` 和 `git diff`，提交前核对 `git diff --cached`、`git diff --cached --check` 和集成编译。只做本地提交。

## 文件与职责

| 文件 | 职责 |
| --- | --- |
| `custom_components/laifen_l1_pro/client.py` | 单事务期限和会话额度，型号握手，失败分类与清理。 |
| `custom_components/laifen_l1_pro/{adapter,runtime}.py` | 传递配置条目已经识别的 FL71 身份，复用 HA 建连入口。 |
| `tests/test_connection_modes.py` | 使用已存在的模拟灯和 GATT 会话测试 deadline、补连、释放、写入和间隔回读。 |
| `AGENTS.md` | 随实现维护短连预算、补连和写入确认的长期约定。 |
| 本计划 | 分阶段提交和真机验收记录。 |

## Review Focus

| 容易漏测的输入 | 预期行为 |
| --- | --- |
| 旧连接在补连前仍报告连接中，且另一个请求已排队 | 本次请求停止，持有原连接责任，排队请求要等实际清理。见任务 2 的 `test_recovery_stops_when_old_link_cannot_be_released`。 |
| 清理耗尽了剩余预算，或补连期间被取消 | 截止后不再创建会话。取消后保留或释放当前传输，并拒绝旧回调。见任务 2。 |
| 探测未知灯、已登记灯暂缺特征和错误型号 | 只有已登记灯暂缺特征可用额度。型号或特征能力错误沿用不支持。见任务 2。 |
| 握手已补连，之后定时写入丢失答复 | 保留原写入计数，报告无法确认。见任务 2。 |
| App 持有、HA 只读到旧值，或 HA 在同一会话收到旧回调 | 不发生错误的新状态事件。持续连接的状态通知与间隔调度仍通过回归。见任务 2 和任务 3。 |

---

### 任务 1 · 短连期限和会话计数

修改 `client.py` 和 `tests/test_connection_modes.py`。保留 `LampClient.request(wire: int, payload: bytes, expected: int, *, reconcile: bool = False) -> p.Frame` 及事务签名。加入内部 `_start_short_session() -> p.Frame`，在短连事务中为待新建的会话分配共享 deadline 和连接额度，并返回已验证的型号帧。连续模式继续使用现有入口。

- [ ] **Red**　`test_short_start_budget_includes_first_model_reply` 用短测试预算和受阻的型号写入，断言底层连上后仍在同一预算内失败，且 `[request for request in link.requests] == [(p.READ_MODEL, b"")]`、`not link.is_connected`。若第一个请求就是型号，断言一条连接仅发送一次型号查询。
- [ ] **Red**　`test_schedule_reconciliation_respects_the_original_deadline` 以可控时钟耗尽第一次建连时的预算，模拟定时写入已发送且答复含糊。断言 `len(lamp.links) == 1`、写入只发一次且请求报告未确认。正常期限内仍通过现有第二条连接只读核对的测试。
- [ ] **Red 验证**　运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests -p test_connection_modes.py`，核对新测试在缺少共享 deadline 的路径失败。Windows 上可显式指定同版解释器；使用嵌入版时由测试驱动把当前仓库加入 `sys.path`。
- [ ] **Green**　用 `asyncio.timeout_at` 在每次短连建连和型号验证外应用同一个 deadline，开始新会话前核对剩余时间和至多两次会话的计数。普通读写及成功握手后的只读核对保留既有超时。事务退出时复位 deadline 和计数，复用原断连清理逻辑。
- [ ] **验证并提交**　重跑短连与启动回归，运行 `git diff --check` 和 `uv run --no-project --python 3.14.10 python -m compileall -q custom_components/laifen_l1_pro`。结果通过后提交 `fix(bluetooth): bound FL71 short-session preparation`。

### 任务 2 · 握手失败后补连一次

修改 `client.py`、`adapter.py`、`runtime.py`、`tests/test_connection_modes.py` 和 `AGENTS.md`。复用任务 1 的 `_start_short_session() -> p.Frame`。为 `LampClient` 与 `create_client` 增加仅供配置运行路径传入的关键字 `known_lamp: bool = False`。已登记条目的短连运行时传入 `True`。

- [ ] **Red**　`test_short_model_write_not_connected_recovers_once` 让第一条已建立的模拟连接在 `0x4102` 写入时返回结构化 D-Bus `Failed/Not connected`。断言两条连接的命令分别为 `[p.READ_MODEL]` 和 `[p.READ_MODEL, p.READ_STATUS]`，先断开第一条再打开第二条，设备读数来自第二条。
- [ ] **Red**　`test_known_lamp_retries_missing_characteristic` 给已登记灯的首条连接缺少 FF02，断言第二条可读回。对未识别的新探测和错误模型、错误服务归属或属性断言首次失败即结束。已有连接但握手无回复可补连，建连函数本身失败仍只调用一次连接入口。
- [ ] **Red**　`test_recovery_stops_when_old_link_cannot_be_released`、`test_recovery_cleanup_consumes_the_deadline` 和 `test_cancelled_recovery_does_not_reopen` 分别固定释放失败、清理已经超预算和取消。断言只有一条连接被发起，已登记的连接所有权按清理结果处理，后续事务和迟到回调遵守会话隔离。
- [ ] **Red**　`test_two_failed_handshakes_keep_confirmed_state` 先取得一份状态，再让后续首次与补连均失败，断言失败事务只用两条连接且状态未被替换。 `test_preflight_recovery_consumes_schedule_reconciliation_slot` 让握手先失败一次、后续定时写入答复丢失，断言 `len(lamp.links) == 2`、只发一次定时写入且结果无法确认。现有只读核对用例保留。
- [ ] **Red 验证**　运行任务 1 的短连测试命令，核对新测试因缺少握手恢复或身份区分而失败。
- [ ] **Green**　区分底层未交付连接、会话就绪前的暂时传输故障和不支持设备。已有连接在订阅或型号交换时明确失去链路、收到 `org.bluez.Error.NotConnected` 或 `org.bluez.Error.Failed` 且详情为 `Not connected`，以及型号答复超时，均可在释放后使用同一剩余额度。仅已登记灯可按暂时故障处理缺少 FF02，条目模拟适配器转发相同的 `known_lamp` 关键字。首次正常操作前允许这一次恢复，定时只读核对沿用相同额度，握手成功后的命令只按原流程发送。将长期约束写入 `AGENTS.md`。
- [ ] **验证并提交**　运行 Python 3.14.10 全量 `python -m unittest discover -s tests`、集成编译及 Git 空白检查。仅暂存实现、测试与对应约定，提交 `fix(bluetooth): retry a failed FL71 short handshake once`。

### 任务 3 · 整体审阅和原实例验收

仅在本地实施计划维护结果。候选用通过验证的提交打包，部署前备份用户的原集成目录和条目配置。测试期间保留现有设备、22 个实体 ID、自定义字段和原有自动化。修改与恢复按原 HA 的正常配置入口办理。

- [ ] **独立审阅**　由未编写实现的审核者检查从 `5f3db89` 到候选提交的运行改动，重点核对截止时间、取消、旧回调、实际写入次数、服务入口和旧选项。有需修正的反馈按对应行为先复现再修复。部署前重跑全量测试、编译、翻译、服务定义和 `git diff --check 5f3db89..HEAD`，记录结果。
- [ ] **部署并确认加载**　核对原 HA Core 为 `2026.12.0`，保存实际运行文件校验和、原始配置、灯光状态和实体登记。用候选的 `custom_components/laifen_l1_pro/` 做一次正常校验和加载，核对候选文件。部署失败时恢复备份并验证原连接。
- [ ] **App 接管和手动控制**　切按需短连，先取得一次实际 `0x8103` 回读并观察释放。用徕芬 App 连接和实际改变色温。App 持有时检查 HA 的请求及此前确认的读数，App 释放后检查 HA 可再次回读。同样验证间隔模式在首次 60 秒到期前处理一个显式请求。
- [ ] **10 轮和自动化**　原实例以 60 秒连续观察 10 轮后台回读，按轮记录 `0x4103`、匹配的 `0x8103`、补连次数、耗时和连接释放。用只含本灯色温实体的临时状态触发器核对 App 改色温并释放后的自动化轨迹，排除未知及不可用的转变，后续同读数不得新增轨迹。App 占用、手动请求和验收轮次分开计数。若有失败，记录真实错误并评估代理、控制器或 BlueZ。
- [ ] **恢复并提交记录**　清理临时自动化和监控，恢复验收前的模式、间隔和灯光，核对原设备及实体登记。候选未满足真机验收时还原原集成和自动回读。确认恢复后记录实际结果，提交 `docs(qa): record FL71 short-session recovery acceptance`。
