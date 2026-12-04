# 日常看板使用指南

这份 [HA 原生看板示例](../examples/laifen_l1_pro_dashboard.yaml)面向 Home Assistant Core 2026.12.0，可以导入到独立的仪表盘。

- 「灯光」首屏可一键开关整灯、选择场景，独立开关和调节上下灯亮度，并调整整灯共享的色温。手动调整正在使用的预设时，状态回读会显示「自由调节」。
- 「设置」集中显示延时关闭、智能夜灯、感应与自适应、按键提示音。开关关闭时仍可编辑延时时长或夜灯起止时间。调整感应距离和保持时长前，请先开启整灯和入座感应。

## 导入看板

1. 打开「设置 → 设备与服务」，选择徕芬 L1 Pro 的设备详情页。在实体的设置中找到该灯具的实际实体 ID。
2. 复制 [看板 YAML](../examples/laifen_l1_pro_dashboard.yaml)，按下表替换所有占位 ID。复制的是整个 YAML，包含顶层 `views`。
3. 打开「设置 → 仪表盘 → 添加仪表盘」，创建空白看板。进入编辑模式，从右上角菜单打开「原始配置编辑器」，粘贴并保存修改后的 YAML。 [HA 新建仪表盘](https://www.home-assistant.io/dashboards/dashboards/#creating-a-new-dashboard)
4. 打开「灯光」页核对开关、场景和亮度，再到「设置」页检查各控件对应同一盏灯。

### 实体 ID 对照

| 设备详情页实体 | YAML 占位 ID |
| --- | --- |
| 整灯（默认显示设备名称） | `light.laifen_example_master` |
| 场景 | `select.laifen_example_scene` |
| 上灯 | `light.laifen_example_upper` |
| 下灯 | `light.laifen_example_lower` |
| 共享色温 | `number.laifen_example_color_temperature` |
| 延时关闭 | `switch.laifen_example_delay_enabled` |
| 延时关闭分钟 | `number.laifen_example_delay_minutes` |
| 智能夜灯 | `switch.laifen_example_night_enabled` |
| 夜灯开始 | `time.laifen_example_night_start` |
| 夜灯结束 | `time.laifen_example_night_end` |
| 入座感应 | `switch.laifen_example_seat_enabled` |
| 感应距离档位 | `select.laifen_example_seat_distance` |
| 感应保持时长 | `number.laifen_example_seat_hold_seconds` |
| 亮度自适应 | `switch.laifen_example_auto_brightness` |
| 日光同行 | `switch.laifen_example_daylight` |
| 按键提示音 | `switch.laifen_example_key_sound` |

有多盏灯时，可以为每盏灯新建一个独立看板。每份 YAML 分别用对应设备页的实体 ID 替换整张表，方便通过看板名称区分灯具。

## 设备详情页和自动化

设备详情页「控制」首行是整灯开关，默认以设备名称显示。点「上灯」或「下灯」的名称，可以在 HA 原生灯光详情中调整各自的亮度。共享色温可在「控制」里直接调整。HA 保留已有的实体自定义名称，使用默认名称时才会按主实体置顶。 [HA 主实体命名](https://contributors.home-assistant.io/blog/2023/06/28/entity-name-changes/)

按键提示音、延时关闭分钟、夜灯开始和夜灯结束位于设备详情页的「配置」。这四项的默认语音暴露和自动生成看板展示随分类调整。若原有整设备或区域动作需要控制这些配置实体，请在该动作中明确选择实体。已有按实体 ID 配置的看板和自动化可继续引用原实体。 [HA 实体分类说明](https://contributors.home-assistant.io/core/entities/registry/#entity-categories)

灯具本地定时的查询与编辑见 [场景和定时](../README.md#场景和定时)。故障和设备报告的感应参数在设备详情页的「诊断」查看。
