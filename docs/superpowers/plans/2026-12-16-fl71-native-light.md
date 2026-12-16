# FL71 原生灯光与感光协议实施计划

> 按 Superpowers executing-plans 逐项验证，完成后勾选。

**目标** 在原整灯实体提供原生调光、色温和场景，随后核实感光数据。

**架构** 灯光实体处理 HA 参数。协调器在同一蓝牙事务内读取、计算并核对。后续协议调查单独记录，不改变控灯流程。

**技术基线** HA Core 2026.12.0，uv 选择 Python 3.14.10，原生 light 和 Tile。

**设计** [整灯原生调光与感光核对](../specs/2026-12-16-fl71-native-light-design.md)

## 约束和复核重点

保留所有实体 ID、翻译名称、动作和连接模式。提交遵循 [仓库约定](../../../AGENTS.md)。每笔写入只发一次。检查关机恢复、关闭灯区保留的亮度、极低亮度取整、色温快捷键落在两档之间，以及短连缓存与实灯冲突。

## 提交边界

1. `docs(plan): define native FL71 light controls and sensor checks` 提交本计划与设计。
2. `feat(light): add proportional dimming, color temperature and effects` 提交灯光控制、测试、界面翻译与用法。
3. `docs(protocol): record FL71 light sensor evidence and validation limits` 提交感光调查结论与核对方法。

## Task 1 整灯与原生弹窗

- [x] 扩展 `tests/test_connection_modes.py` 的模拟灯和 HA 桩。先写用例并执行 `python -m unittest discover -s tests`，确认当前整灯不支持新控件。
- [x] `custom_components/laifen_l1_pro/coordinator.py` 为 `async_set_master` 接入开灯参数。取最大开启亮度，将 100/50 调为 60/30。验证 0 关灯、1% 下限、单灯、关机恢复和短连 toggle 先读后写。
- [x] 同目录 `light.py` 声明 COLOR_TEMP 和 EFFECT，亮度 1–255，色温 3833 K 取 3830 K，效果与场景同步。验证预设切换、组合覆盖、未知场景、状态通知与写入未确认。
- [x] 核对 `services.yaml`、`strings.json`、`translations/en.json` 和 `translations/zh-Hans.json`，为效果设置双语标签。更新 `examples/laifen_l1_pro_dashboard.yaml`、`docs/daily-dashboard.md`、`README.md`。
- [x] 全套单测、真实 HA 加载及动作检查、编译和 Git 差异检查通过后提交。分别注明模拟与实机范围。

初版整灯在新增的 7 项检查中全部失败。补入调光和效果后，另以低亮度往返、灯区尚未恢复和主动通知检查状态。测试 100/12 调到 1/1，再改色温、调回 100%，应恢复 100/12。只在本次连续调光中保留比例，设备另改灯区、切换预设、关灯或集成重载后按新读数计算。

验证使用 Python 3.14.10 和真实 HA Core 2026.12.0，蓝牙适配器及灯具由模拟端提供。71 项单测通过。三种连接模式均加载成功，22 个实体的 ID 与基准一致。HA 翻译接口返回中英文各 6 个效果名称，与场景选项一致。覆盖亮度、色温、效果、开关、间隔回读与未确认写入。动作与示例 YAML 检查通过。此次未连接实灯。

## Task 2 感光核对

- [ ] 用 `protocol.py` 解码既有样本，核对长度、校验、开关前后差异、故障和其他通知。结合可获得的应用资料检查是否有独立照度字段。
- [ ] 在本计划记录证据边界和明暗对照方法，更新 `README.md` 的用户说明。复核公开内容和编译后提交。
