# Laifen L1 Pro for Home Assistant

通过本地 BLE 控制徕芬 L1 Pro（FL71）。以 Home Assistant Core 2026.12.0 为支持基线。

| HA 控件 | 功能 |
| --- | --- |
| 灯光 | 整灯按比例调光，上下灯独立开关和亮度，共享色温 2900–5700 K |
| 场景 | 五个灯具预设、自由调节，以及用 HA 脚本保存的上下灯组合 |
| 功能 | 入座感应、按键提示音、亮度自适应、日光同行、智能夜灯、延时关闭 |
| 参数与诊断 | 夜灯起止时间、延时分钟、感应距离三档、保持时间 10–300 秒、固件及故障状态 |
| 灯具定时 | 读取、新建、编辑、启停、删除。支持开灯、关灯或开关时段 |

## 安装

在 **HACS** 或「设置 → Marketplace」中搜索 **Laifen L1 Pro** 并下载该集成。完成后重启 Home Assistant Core，然后[添加灯具](#添加灯具)。

### 手动安装

<!-- ha-marketplace:exclude-start -->
如果暂时搜不到集成，可点击下方按钮在 Marketplace 中打开仓库。下载集成后重启 Home Assistant Core。

[![在 Home Assistant 的 Marketplace 中打开 Laifen L1 Pro](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Juicpt&repository=ha-laifen-l1-pro&category=integration)
<!-- ha-marketplace:exclude-end -->

也可以从 GitHub 下载并手动复制文件。

1. 从[最新发布页](https://github.com/Juicpt/ha-laifen-l1-pro/releases/latest)下载 `Source code (zip)` 并解压。
2. 将解压后的 `custom_components/laifen_l1_pro` 文件夹复制到 HA 配置目录的 `custom_components/` 下。
3. 重启 Home Assistant Core。

## 添加灯具

确保灯具在 HA 的蓝牙覆盖范围内，打开「设置 → 设备与服务」。

- 如果 HA 已发现灯具，选择该设备并按提示确认。
- 如果没有看到灯具，选择「添加集成 → Laifen L1 Pro」，从扫描结果中选择灯具，或输入灯具的 BLE 地址。

添加成功后，在设备页点 **本灯总开关** 的名称，打开 HA 原生灯光详情。可调亮度、切换色温并使用收藏的色温，或在「灯光效果」里选择五个预设和「自由调节」。原有的「场景」和「共享色温」仍然可用。

整灯亮度显示已开启灯区中的最高值。上灯 100%、下灯 50% 时，把整灯调到 60%，两区会变为 60% 和 30%。单独关闭的灯区保持关闭。调到 0 会关闭整灯。关灯时直接指定亮度，会先开灯，再按灯具恢复的灯区调节。

如果连接失败，先关闭手机上的徕芬 App 或断开 nRF Connect 与灯具的连接，再重试。

[日常看板使用指南](docs/daily-dashboard.md)

## 更新

- 通过 **HACS 或 Marketplace** 安装的用户可在原渠道更新集成。如果 Marketplace 尚未显示新版，可在集成页面的菜单中选择「刷新信息」。
- 如果安装时[手动复制了文件](#手动安装)，请下载并解压新版，用其中的 `laifen_l1_pro` 文件夹完整替换原目录。

更新后重启 Home Assistant Core，继续使用原有设备，无需重新添加。

[变更日志](CHANGELOG.md)

## 蓝牙连接

在「设置 → 设备与服务 → Laifen L1 Pro → 配置」切换连接模式。

| 模式 | 状态更新 |
| --- | --- |
| 持续连接（默认） | 保持蓝牙连接，接收灯具主动通知。 |
| 按需短连 | 控灯或手动刷新时尝试建连，回读后释放，App 可在空闲时接管。 |
| 间隔式短连 | 保留随时控灯和手动刷新，另按间隔短连回读。默认 60 秒，可配置。 |

建议保留默认的「持续连接」。在部分蓝牙环境中，短连可能反复握手失败，导致控灯失败或状态长时间不更新。遇到这种情况，请在集成配置中切回「持续连接」。[已知兼容性问题](CHANGELOG.md#v030)

设备页的「刷新灯具状态」也可由自动化调用 `button.press`。App 占用时，HA 保留最后确认的读数。间隔模式会在下一次成功回读后更新，两次顺利回读相隔约为设定间隔加一次短连耗时。

两种短连中，HA 的亮度步进和「上一选项／下一选项」按最近一次回读的值计算。刚用 App 或遥控器改过灯时，可先刷新再执行这些动作，或直接指定亮度和场景。

## 场景和定时

整灯支持 HA 原生 `light.turn_on`。以下示例切到「屏幕阅读」，请替换为设备页的实际实体 ID。

```yaml
action: light.turn_on
target:
  entity_id: light.laifen_example_master
data:
  effect: screen_reading
```

可选效果为 `free`（自由调节）、`reading`（全桌读写）、`screen_reading`（屏幕阅读）、`focus`（专注提升）、`drawing`（绘画文创）和 `story_time`（童话伴读）。同时给出 `brightness_pct` 或 `color_temp_kelvin` 时，先以所选预设为基础，再应用指定值。实际改变了预设参数时，场景显示「自由调节」。色温按最接近的 10 K 设置。

使用「开发者工具 → 动作」或自动化编辑器选择灯具。以下服务的 `device_id` 由 HA 的设备选择器填写。

```yaml
action: laifen_l1_pro.apply_lighting
data:
  device_id: YOUR_LAMP_DEVICE_ID
  upper_on: true
  upper_brightness_pct: 100
  lower_on: true
  lower_brightness_pct: 25
  color_temp_kelvin: 4000
```

把组合动作保存为 HA 脚本，即可在看板或自动化重复调用。上下灯共用同一个色温。预设期间手动调光会回到自由调节。

定时先用 `laifen_l1_pro.get_schedules` 读取。创建使用 `create_schedule`，编辑使用 `update_schedule`，两者需要选择状态、类型和重复方式。按周重复用 `weekdays`，例如 `[mon, wed, fri]`。灯具按当地时间保存时分。修改现存定时使用查询返回的 `schedule_id`。有五个定时槽时，满表会提示用户。

```yaml
action: laifen_l1_pro.create_schedule
data:
  device_id: YOUR_LAMP_DEVICE_ID
  enabled: true
  mode: turn_off
  repeat: daily
  end: "23:00"
```

用 `set_schedule_enabled` 启停已有条目，`delete_schedule` 删除选中的条目。

## 亮度自适应和感光状态

在设备页「控制」开启「亮度自适应」，由灯具自行调节。上下灯显示灯具通过蓝牙回报的亮度百分比。仅凭百分比不变，无法判断灯具是否正在自动调光。在「诊断」里可查看「光感异常」，也可点「刷新灯具状态」同时查询状态和故障。短连模式下，未读到故障信息时该项显示不可用。

目前已核实的蓝牙回包没有给出环境照度、目标照度或正在自动调光的标志。开启自适应只表示功能已启用。需要按 lux 触发自动化时，可使用独立照度传感器。

## 入座感应和智能夜灯

修改感应距离或保持时间前，先开启整灯和入座感应。距离可选 100、150 或 200 cm。若保持时间已获写入确认，灯具仍报告旧值，集成会在适用时补发一次当前距离，由灯具回读确认。若感应在此期间自动熄灯，重新开灯后可核对已保存的参数。

智能夜灯可设置开关和起止时间，支持跨午夜。在测试固件上，设定时段内通过 HA、灯具定时或灯杆按键开灯仍沿用原场景和亮度。当前版本提供夜灯参数的读写，灯具是否自动切换夜灯由固件决定。

## 许可

使用 [MIT License](LICENSE)。
