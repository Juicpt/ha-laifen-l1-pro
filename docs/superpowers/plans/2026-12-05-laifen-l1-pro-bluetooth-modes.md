# FL71 蓝牙连接模式 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在同一 HA 集成条目上提供可切换的持续连接、按需短连和间隔式短连，两种短连均在收到控灯或手动刷新请求时尝试建连。

**Architecture:** `LampClient` 串行管理 GATT 事务和释放，`LampCoordinator` 决定读写顺序并发布设备确认的状态。HA 条目根据模式管理后台任务，原生选项流程和配置按钮提供用户入口。

**Tech Stack:** Home Assistant Core 2026.12.0、Python 3.14.10、uv、HA Bluetooth、Bleak、`unittest`。

**Spec:** [已确认的 FL71 蓝牙连接模式设计](../specs/2026-12-05-laifen-l1-pro-bluetooth-modes-design.md)

## Global Constraints

- 实现基线为 `codex/fl71-startup-recovery` 上的 `9899715`，保留 `2362de1` 已验证的 4102 启动恢复。试作 `222da05`、`f6f8b8f` 和 `6c54fe7` 仅用于按测试选取实现。
- 持续连接是默认模式。两种短连加载时均不建连，初次读到前为未知，随后保留本次运行内最后确认的值。短连在事务结束后释放 BLE，App 占用时请求可能失败，HA 在下一次成功读回后更新状态。
- 间隔用正整数秒，默认 60 秒。首轮等一个完整间隔，之后每轮结束再等一个完整间隔。间隔只安排后台回读，显式请求由同一串行入口即时处理。
- 保留原设备和既有实体 ID、自定义名称、现有服务接口及自动化。设备页和配置界面使用 HA 原生控件，同步检查英文、简体中文和 `services.yaml` 的入口。
- 用 `uv` 指定 Python `3.14.10` 验证 HA Core `2026.12.0`，最低 Python `3.14.2`。本地缺少可发现的解释器时，用 `--python` 指向已核对的同版本解释器。按阶段做本地 Conventional Commits。安装和使用入口留在简洁的 README，长期运行约定由 `AGENTS.md` 维护。 [HA Python 基线](https://github.com/home-assistant/core/blob/2026.12.0/.python-version) · [HA 运行要求](https://github.com/home-assistant/core/blob/2026.12.0/pyproject.toml)

## Review Focus

1. 第一次 write 超时或旧适配器的回调晚到时，只有当前 GATT 会话能更新状态。见任务 1 的 `test_late_callbacks_do_not_change_active_session`。
2. 取消时第二个请求已排队且适配器迟迟不释放，排队请求在确认释放前不能新建连接。旧运行实例仍负责清理。见任务 1 的 `test_cancelled_request_blocks_reopen_until_released` 和任务 2 的 `test_failed_reload_stops_runtime_before_replacing_it`。
3. App 改灯后，HA 的缓存状态与灯具当前状态不一致，且 HA 灯光配置可指定零亮度。见任务 2 的 `test_toggle_reads_real_state_and_honors_zero_brightness`。
4. HA 数字选择器返回 `45.0`，或拿到布尔值、分数和非有限值。见任务 3 的 `test_interval_number_validation_and_round_trip`。
5. 定时回读到点时，上一个事务刚释放锁，显式请求已经排队。见任务 3 的 `test_poll_skips_waiter_during_lock_handoff`。

## 文件与责任

| 文件 | 责任 |
| --- | --- |
| `client.py`、`adapter.py` | GATT 会话、读写串行、设备确认状态和连接释放。短连与后台忙时跳过在这里统一仲裁。 |
| `coordinator.py` | 原生控制和定时任务的读写与回读、手动刷新、后台状态读取。 |
| `const.py`、`config_flow.py`、`runtime.py` | 解析和保存模式与间隔，按模式加载条目、启停后台任务并清理连接。 |
| `button.py`（新）、`entity.py`、`light.py`、`switch.py` | 原生刷新按钮、冷启动可用性、保留身份、灯光和功能开关的相对操作。 |
| `strings.json`、`translations/en.json`、`translations/zh-Hans.json`、`README.md`、`AGENTS.md` | 中英文选项、按钮与失败提示，简短的使用说明和持续维护约定。 |
| `tests/test_connection_modes.py`（新）、`tests/test_bluetooth_startup.py` | 模拟 GATT、可控时钟和 HA 条目边界，复用既有 4102 启动回归。 |

运行文件位于 `custom_components/laifen_l1_pro/`。每个实现提交前运行 `git diff --check` 和 `uv run --no-project --python 3.14.10 python -m compileall -q custom_components/laifen_l1_pro`，按 `AGENTS.md` 只暂存本阶段文件，检查 `git diff --cached` 和 `git diff --cached --check`。

### Task 1 · GATT 短连事务与清理

**文件**　修改 `custom_components/laifen_l1_pro/{client,adapter,coordinator}.py`，新建 `tests/test_connection_modes.py`。

**接口**　保留 `LampClient.request(wire: int, payload: bytes, expected: int, *, reconcile: bool = False) -> p.Frame`、`transaction() -> AsyncIterator[LampClient]` 和 `close() -> None`。新增 `LampClient(..., disconnect_on_idle: bool = False)`、只读 `LampClient.disconnect_on_idle: bool`、`create_client(hass: HomeAssistant, address: str, *, disconnect_on_idle: bool = False) -> LampClient` 与 `LampReleaseError(LampError)`。

- [x] **Red**　使用模拟适配器记录连接、写入、读回和断开。提交实现前先写以下断言。

  - `test_short_transaction_confirms_and_releases` 在同一条链接上执行读、写、确认读，断言 `connects == disconnects == 1`、`client.state == confirmed`。第二次事务用新连接，连接失败后仍保留 `confirmed`。
  - `test_continuous_transaction_keeps_link_until_lost` 断言两次事务只创建一条连接，健康时 `disconnects == 0`，真实断链后 `client.state is None`。
  - `test_cancelled_request_blocks_reopen_until_released` 在第一次请求中取消并令断开失败，断言在清理结束前第二个请求仍排队。若保有旧连接，第二个请求报告 `LampReleaseError`，`connects == 1`。旧连接可释放后，下次可新建连接。另断言 `close()` 开始后排队的旧运行实例请求不能发包。
  - `test_late_callbacks_do_not_change_active_session` 向新连接间插入旧连接的断开回调和状态通知，断言新连接可以完成确认，发布列表只含当前会话确认的值。
  - `test_ambiguous_schedule_write_verifies_once_without_replay` 模拟丢失定时写 ACK，断言写入包计数为 1，唯一补连只发 `p.READ_SCHEDULES` 对应的读请求。目标一致且其他列表原始条目和容量相同时成功，任一不一致则失败。首次 ACK 正常的测试保留现有灯内定时行为。

- [x] **确认失败**　运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests -p "test_connection_modes.py"`。短连构造参数、保留旧连接或丢包核对的断言必须先失败。
- [x] **Green**　在事务内复用连接。短连退出时在锁内完成清理，用取消屏蔽保护断开，之后再传播取消。单次断开最多 5 秒，每次清理最多尝试两次。若仍连着，撤销会话、保留传输句柄并抛出 `LampReleaseError`，在同一次请求的 `finally` 中避免重复清理。下一次请求先检查并清理该句柄。`close()` 幂等且在第一个等待点前拒绝新操作。旧连接回调不能作用于新会话。持续模式保留健康连接，真实断链后将状态标为未知。其关闭和失败重连同样确认旧链路已释放。
- [x] **Green**　在 `LampCoordinator._write_schedule` 用当前表分配或校验 ID，发送一次定时写入。短连模式只在已发送的写入结果含糊时允许一次只读补连，先确认前一条链接已释放，再读 `p.READ_SCHEDULES`。补连读失败或目标、容量及其他条目的比对失败即报告错误。保留正常 ACK 后同会话的回读，以及持续模式原有的核对路径。
- [x] **验证和提交**　重跑任务测试及 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests -p "test_bluetooth_startup.py"`，两组应为 `OK`。通过阶段检查后提交 `feat(bluetooth): add FL71 short-lived transactions`。

### Task 2 · 持续连接、按需短连与手动刷新

**文件**　修改 `custom_components/laifen_l1_pro/{client,const,config_flow,runtime,coordinator,entity,light,switch}.py`、`custom_components/laifen_l1_pro/{strings.json,translations/en.json,translations/zh-Hans.json}` 和 `README.md`。新建 `custom_components/laifen_l1_pro/button.py`，扩充 `tests/{test_connection_modes,test_bluetooth_startup}.py`。

**接口**　消费任务 1 的 `disconnect_on_idle` 和 `LampReleaseError`。`ConnectionMode(StrEnum)` 先定义 `CONTINUOUS = "continuous"`、`ON_DEMAND = "on_demand"`，通过 `connection_mode_from_options(options: Mapping[str, Any]) -> ConnectionMode` 解析 `CONF_CONNECTION_MODE = "connection_mode"`。`LampIdentity.firmware` 允许 `None`。`LampRuntime.task` 为 `asyncio.Task[None] | None`。`LampCoordinator.async_refresh(*, include_faults: bool = False) -> p.LampState`、`RefreshStatusButton.async_press() -> None` 可被各模式复用。

- [x] **Red**　使用真实的条目入口配合现有 HA stubs、可控 BLE 模拟和原生实体方法。

  - `test_existing_options_select_mode_without_losing_other_values` 断言空选项和旧 `False` 得到 `CONTINUOUS`、旧 `True` 得到 `ON_DEMAND`、合法新值优先。保存后其他选项保持，并由 HA 对原条目重载一次。无效的新值按旧布尔值或默认值解析。
  - `test_short_mode_setup_when_app_owns_lamp` 断言 App 持有连接时 setup 已转发原有平台及按钮，GATT 连接次数为 0、`runtime.task is None`、`state is None`，原设备登记的名称和固件版本保留，灯及原生动作可调用。
  - `test_explicit_commands_can_start_cold_and_keep_confirmed_state_on_failure` 对新条目先直接调用 `light.turn_on`，再用 `button.press` 刷新。分别断言每个请求能主动连接并释放，灯光值实际来自回读。模拟 App 占用时收到连接错误，已确认值不丢失。刷新灯光读成功而诊断失败时保留灯光，诊断不触发另一条连接。
  - `test_toggle_reads_real_state_and_honors_zero_brightness` 把缓存设为关，模拟 App 将灯打开，断言 `light.toggle` 在同一连接先取真实状态再发关闭，覆盖整灯、分区灯和功能开关。读到实际关闭且灯光配置亮度为 0 时，断言开启命令计数为 0。
  - `test_failed_reload_stops_runtime_before_replacing_it` 令旧连接拒绝释放，断言旧任务停止、`unload_entry` 抛出带 `bluetooth_release_failed` 的 `ConfigEntryError`、旧客户端保留，新实例没有建连。随后模拟新 HA 进程，断言按持久化选项加载。用 `test_startup_retry_waits_for_failed_transport_to_release` 验证持续模式首次 4102 失败且无法释放时仍持有旧客户端，确认释放才创建下一客户端。沿用现有正常重试等待 5 秒的断言。

- [x] **确认失败**　分别运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests -p "test_connection_modes.py"` 和同命令下的 `test_bluetooth_startup.py`。预期缺少按需选项、刷新入口和可卸载边界的用例先失败。
- [x] **Green**　由 `LaifenConfigFlow.async_get_options_flow` 返回 `LaifenOptionsFlow(OptionsFlowWithReload)`。`async_step_init(user_input: dict[str, Any] | None = None) -> ConfigFlowResult` 提供名为 `connection_mode` 的下拉选择器。合并已有选项，写入规范字段并移除旧布尔字段。由 HA 在选项实际变更时调度一次重载。 [HA 选项流程](https://contributors.home-assistant.io/core/integrations/options-flow/)
- [x] **Green**　`runtime.setup_entry` 按模式调用同一构造入口。持续模式继续初始化，在可重试错误且成功释放时等待 5 秒再换新客户端，保留通知和既有维护循环。短连从条目地址及设备登记的 `name` 和 `sw_version` 建立身份，名称缺失时用条目标题，随后转发平台。已建链的启动失败若无法释放，将待清理客户端留在该 `entry.runtime_data` 中，由下次 setup 先释放。清理成功的启动失败无需保留运行实例。
- [x] **Green**　`LampRuntime.close` 取消旧任务，调用 `client.close()` 禁止旧运行实例继续接单并等待释放，再回收旧任务。`unload_entry` 只在释放成功后执行平台卸载。释放失败抛出带本地化错误的 `ConfigEntryError`，让 HA 标记 `FAILED_UNLOAD` 并保留原运行实例。停机监听器引用对应实例，供释放失败后再清理。保存的模式随下次 HA 重启应用。 [HA Core 卸载行为](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/config_entries.py#L1086-L1123) · [HA Core 重载行为](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/config_entries.py#L2498-L2514)
- [x] **Green**　在 `coordinator.py` 为 `async_set_master(on: bool | None, *, allow_toggle_on: Callable[[], bool] | None = None) -> None`、`async_set_zone(zone: Zone, on: bool | None, brightness_pct: int | None = None, *, resolve_toggle_brightness: Callable[[], int | None] | None = None) -> None` 和 `async_set_setting(field: Setting, value: bool | int | time | None) -> None` 增加相对操作入口。由短连的原生 `async_toggle` 调用，`None` 表示先回读再决定。保留持续模式原有控灯行为和 HA 灯光配置语义。
- [x] **Green**　在 `button.py` 注册三种模式共用的配置类按钮 `refresh_status`，通过 `run_command(controller.async_refresh(include_faults=True))` 在一条连接刷新灯光并尝试读取诊断。两种短连中允许无缓存的可写实体调用动作，未知属性仍用 `None`。沿用 `<address>_<key>` 和设备标识，未知的固件字段从 `DeviceInfo` 省略。新增 `options.step.init.data.connection_mode`、`selector.connection_mode.options`、`entity.button.refresh_status.name` 和 `exceptions.bluetooth_connection_failed`、`exceptions.bluetooth_release_failed` 的中英文翻译。连接错误提示检查灯的距离或先释放 App，释放错误提示重载失败时重启 HA。README 简述模式及刷新入口，核对 `services.yaml` 中现有服务，刷新使用原生 `button.press`。
- [x] **验证和提交**　两组新增和启动回归测试都应为 `OK`。阶段检查通过后提交 `feat(ha): add on-demand FL71 connections and manual refresh`。

### Task 3 · 间隔式短连与自动化回读

**文件**　修改 `custom_components/laifen_l1_pro/{client,const,config_flow,coordinator,runtime}.py`、`custom_components/laifen_l1_pro/{strings.json,translations/en.json,translations/zh-Hans.json}`、`README.md`、`AGENTS.md` 和 `tests/test_connection_modes.py`。

**接口**　消费任务 2 的模式和值解析、条目生命周期和显式刷新。新增 `ConnectionMode.INTERVAL = "interval"`、`CONF_REFRESH_INTERVAL = "refresh_interval_seconds"`、`DEFAULT_REFRESH_INTERVAL = 60` 和 `refresh_interval_from_options(options: Mapping[str, Any]) -> int`。`LampClient.transaction(*, skip_if_busy: bool = False) -> AsyncIterator[LampClient | None]`、`LampCoordinator.async_poll_status() -> p.LampState | None`、`_maintain_interval(controller: LampCoordinator, interval: int) -> None`。

- [x] **Red**　使用可控的 `asyncio.sleep` 和事件确定顺序，避免真实等待一分钟。

  - `test_interval_number_validation_and_round_trip` 断言未设置为 `60`，输入 `45.0` 保存并读回整数 `45`，依次切换按需和持续再切回仍为 `45`，新运行实例从已存值读取。对 `True`、`0`、`-1`、`1.5`、`inf`、`nan` 给表单错误，旧存储出现无效值时回退到 `60`。
  - `test_explicit_actions_run_before_first_poll` 在首轮 `sleep(60)` 仍挂起时完成控灯和手动刷新，断言两次分别尝试建连并在确认读回后断开。到点后后台只读 `p.READ_STATUS`。在 `test_explicit_action_follows_inflight_poll` 让轮询先取得事务，断言显式操作在它释放后执行，时钟无需再推进一个间隔。
  - `test_poll_skips_waiter_during_lock_handoff` 在持锁操作与排队操作交接时触发后台读取，断言返回 `None`、连接计数保持、后台继续等待一个完整间隔，并核对任意时点最多一条事务在读写。
  - `test_poll_cadence_retains_state_while_app_is_connected` 按 `45` 秒交替模拟成功、一次 App 占用、再次成功。断言每轮结束后下一次睡眠都为 `45`，失败轮只有一个后台事务，读取相同值不会再次发布状态，读取变化才发布，且连续慢轮次不补跑。
  - `test_reload_or_stop_cancels_pending_poll` 模拟间隔变更及切到按需，断言旧计时器与旧连接已清理。新间隔首轮等待新值，按需无后台任务。

- [x] **确认失败**　运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests -p "test_connection_modes.py"`。应先看到缺少间隔选项、忙时跳过或后台行为的断言失败。
- [x] **Green**　在 `LaifenOptionsFlow.async_step_interval(user_input: dict[str, Any] | None = None) -> ConfigFlowResult` 使用 HA 数字输入框，最小值和步长均为 1，单位为秒。额外验证值为有限正整数且类型为 `int` 或 `float`，排除 `bool`。接受的值规范化为整数。仅选择间隔模式时进入这一步，回填已存间隔，选择其他模式时合并保存原间隔。
- [x] **Green**　客户端事务在首个挂起点前登记活跃及排队的请求，并在退出和等待取消时注销。后台以 `skip_if_busy=True` 请求事务，发现已有请求则返回 `None`。所有显式请求按原入口串行排队。协调器的后台事务仅读灯光状态，清理结束后才返回。
- [x] **Green**　间隔模式完成平台转发后创建一个后台任务。循环先 `await asyncio.sleep(interval)`，再读或跳过。一次 `LampError` 只结束当轮，保留确认状态，取消时由事务清理并退出循环。README 用短表补齐三种模式、手动刷新、App 占用和状态时效。翻译补齐间隔名称、秒数和输入错误。`AGENTS.md` 记录后台读取必须使用同一事务入口并对已排队的显式操作让行。
- [x] **验证和提交**　运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests`，既有 20 个基线测试与新增用例都应通过。阶段检查通过后提交 `feat(bluetooth): add configurable FL71 interval state refresh`。

## 全量验证与本机验收

- [x] **审阅候选版本**　按已选择的 Superpowers 执行方式完成独立审阅。重新运行全量测试、编译、`git diff --check 9899715..HEAD`，核对三次实现提交及变更范围。核对英文、简体中文实体和选项，检查 `services.yaml` 与已注册动作仍一致。
- [x] **部署到既有验收实例**　采用 HA Core `2026.12.0`，记录原集成文件、条目选项、22 个既有实体 ID 和灯的初始状态。备份并替换集成子目录，`ha core check` 通过后重启 Core，确认加载的是候选文件。加载失败时还原备份并重启，确认恢复后再继续修正。
- [ ] **持续连接**　默认设置下确认灯光状态回读、原生动作和诊断可用。用遥控器关、开各一次，以通知时间和主动查询时间验证实时推送。4102 首次写入断开后恢复由启动回归模拟，不人为破坏真机连接。
- [ ] **按需短连**　切换后检查原连接释放。由用户在 App 连灯时重载，HA 可加载且空闲无主动连接。App 占用时触发 HA 刷新和控灯，记录失败提示与保留读数。使 App 释放后手动刷新，核对实际新值并确认 App 能再次接管。检查首次无缓存时原生控制仍可工作。
- [ ] **间隔式短连**　设置 60 秒，在首轮到期前分别发起控灯和手动刷新，记录请求、BLE 建连及断开的时点。观察至少两轮成功回读。令 App 占用跨过一轮，确认 HA 保留上次状态。让 App 改灯后释放，以现有灯实体的明确状态转换触发一次本地验收自动化，并核对 trace。记录两次成功读取间隔以及回读成功至 HA 更新的实测时间。两次成功读取间发生并恢复的变化可能不会出现在 HA 历史中。 [HA 状态触发器](https://www.home-assistant.io/triggers/state/)
- [ ] **切换与恢复**　改用自定义间隔，切到按需再切回并重启，核对保存值和旧后台任务已退出。App 释放后切回持续模式确认通知恢复。比较既有 22 个实体 ID、自定义名称和设备登记，确认只新增一个原生刷新按钮。核对中英文界面与动作。清理验收自动化，恢复验收前的灯光和条目设置，并在本计划的验收记录中登记去标识化结果。
- [ ] **交付**　归档实际通过的本地检查和已装到验收机的候选提交。发布版本和标签属于另一个获授权的发布步骤，按 `docs/releasing.md` 执行。

## 实施与验收记录

### 本地实现

- `4eb8003` 完成蓝牙短连事务与连接清理，阶段回归 27 项通过。
- `bea64b9` 完成 HA 原生模式选项和手动刷新，阶段回归 33 项通过。
- `5d343e4` 完成间隔回读和可配置周期，阶段回归 39 项通过。
- 独立审查覆盖 `714f9d4..5d343e4`。`4f1dea5` 修复新设备探测失败后保留连接、定时写入后丢失链路的只读核对，以及停机监听器清理。HA 的亮度步进和上一／下一选项由 Core 根据缓存预先计算，README 说明了这一限制。
- `0af21d3` 为新短连补上只读型号握手，并改用目标 HA 的设备信息属性。`665bdd5` 在释放链路前结束通知订阅。延长等待的试验已移除。
- 最终在 Python 3.14.10 上运行 44 项测试通过，集成编译、翻译结构、服务定义和 Git 空白检查通过。HA 模拟测试覆盖首轮到期前控制、等待已有事务、失败时保持已确认状态及配置重载。

### 实机验收

- 在原 HA Core 2026.12.0 实例备份并部署候选版本。配置校验及重启通过，原设备登记和 22 个实体 ID 保留。中文界面验证持续、按需、间隔三种模式及原生刷新按钮。英文翻译已通过文件和字段检查。
- 持续连接稳定时，多轮 (0x4103) 主动查询返回真实状态，徕芬 App 该轮连接失败。切到按需后，App 可接管并开灯，HA 在 App 持有连接时可重载。App 退出并隔离手机蓝牙后，HA 有成功读回 App 开灯状态并释放连接的样本。
- 间隔模式实机验证了默认 60 秒、拒绝 0 秒、保存 45 秒，以及切换模式后回填 45 秒。启用 60 秒模式后约 19 秒发起了一次显式刷新。蓝牙记录相邻两轮后台连接尝试约隔 60.5 秒。连续回读未通过，失败轮次保留最后确认值。
- 抓包显示，BlueZ 报告已连接和服务已解析，订阅方法返回成功，随后的首个 `0x4102` 写请求立即得到 `org.bluez.Error.Failed: Not connected`。手机蓝牙关闭时，按需和持续模式均复现。断电重插及仅清除此未配对灯具的 BlueZ 发现记录，都有恢复一次回读后再次失败的样本。实际写前延长等待和断连前取消订阅均未使连续短连稳定。
- 真机连续回读、App 改灯后由间隔读取触发自动化、此次候选版本的原装遥控器实时同步仍待验证。仅用于验收的自动化已移除，手机蓝牙恢复为开启。已切回持续连接并还原验收前集成文件，23 个运行文件与备份逐一比对一致，22 个实体 ID 和用户字段保留。原版本恢复后连续两轮收到 `0x8103` 状态，设备页确认整灯关闭、色温 4000 K。

### BlueZ 短连故障复查

- 原验收实例运行 HAOS 18.4，宿主机日志确认 `bluetoothd` 为 5.85。暂停徕芬集成并关闭手机蓝牙后，直接调用 BlueZ 的四次连接均报告 `Connected=true`、`ServicesResolved=true`。三次失败的连接在发送查询前就缺少 `FF02.MTU`，直接读 `FF02` 和写只读查询 `0x4102` 都立即返回 `Not connected`。成功样本的 MTU 为 247，读写均成功。
- BlueZ 在服务发现失败时也可将 `ServicesResolved` 设为 `true`。`FF02` 的 GATT 客户端为空时，`StartNotify` 可以先登记订阅并返回成功，同一特征的 `WriteValue` 会立即拒绝写入。这个路径解释了异常时连接标志、订阅响应和写入结果的差异。 [BlueZ 5.85 服务解析](https://github.com/bluez/bluez/blob/5.85/src/device.c#L3117-L3132) · [BlueZ 5.85 GATT 写入](https://github.com/bluez/bluez/blob/5.85/src/gatt-client.c#L1027-L1040) · [BlueZ 5.85 通知订阅](https://github.com/bluez/bluez/blob/5.85/src/gatt-client.c#L1654-L1665)
- 仅清除这盏未配对灯的发现记录可恢复个别连接，随后仍出现已解析但没有导出 GATT 特征的连接。四组各三次短连均未恢复稳定读写。同一个 `bluetoothctl` 进程保持在线时，仍观察到连接失败和连接返回成功后写入失败。
- 两次不发送灯具指令的直接采样中，BlueZ 分别在报告已连接约 63 毫秒和约 2 秒后发出断开信号，原因分别为 `Unknown` 和 `Local`。现有 SSH 入口位于 HA App 容器，无法直接抓取宿主机 HCI 事件。控制器、内核与灯具之间最初触发 ATT 失败的位置待宿主机抓包确认。 [HAOS 宿主机调试入口](https://contributors.home-assistant.io/os/operating-system/debugging/)
- 原集成已恢复为持续连接，23 个运行文件与原备份一致。复查捕获到相隔约 60 秒的两次 `0x4103` 主动查询，两次均收到 `0x8103` 回读。手机蓝牙已恢复开启。Python 3.14.10 集成编译和 29 项蓝牙回归通过。修复后的 App 接管、连续短连回读和自动化触发仍待实机复验。

### HAOS 宿主机 HCI 复查

- 在同一 HAOS 18.4 实例临时启用宿主机 SSH，以只读 HCI 监听器采集该灯具的连接数据，并与 BlueZ D-Bus 时间对齐。抓到两次 `Connected=true`、`ServicesResolved=true` 时的 `0x4102` 写入失败，写入报错后两个属性仍为 `true`。
- 两次失败中，宿主机在同一个 ATT 固定通道（CID `0x0004`）接连收到两条 `Exchange MTU Request`，采样间隔约 9 和 12 微秒。两条请求之间没有从宿主机发出的 MTU 响应，后续也没有服务发现请求或 `0x4102` ATT 写包。BlueZ 5.85 在前一个入站请求仍待响应时收到新请求，会关闭 ATT 通道。这解释了基础 LE 连接仍在、灯光特征却无法写入的现象。重复请求在空口上的来源尚待验证。 [BlueZ 5.85 ATT 请求处理](https://github.com/bluez/bluez/blob/5.85/src/shared/att.c#L1015-L1034)
- 成功对照中，宿主机回复第一条 MTU 请求后才收到第二条，随后完成服务发现，`0x4102` 和 `0x4103` 分别收到 `0xC102` 和 `0x8103`。另有两次在任何 ATT 交换前失败，控制器报告连接成功约 65 和 73 毫秒后返回 `0x3E`。 [Bluetooth 控制器错误码](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/architecture%2C-mixing%2C-and-conventions/controller-error-codes.html)
- 原集成已恢复持续连接，复查收到 `0x4103` 对应的 `0x8103` 回读。临时公钥和 HA 登录授权已撤销，确认宿主机调试 SSH 停止。短连的 ATT 兼容性与链路稳定性仍待修复，App 接管、连续短连回读和自动化触发仍待实机复验。
