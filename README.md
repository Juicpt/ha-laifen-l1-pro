# Laifen L1 Pro for Home Assistant

通过本地 BLE 控制徕芬 L1 Pro（FL71）。以 Home Assistant Core 2026.12.0 为支持基线。

<!-- ha-marketplace:exclude-start -->
[![在 Home Assistant 的 Marketplace 中打开 Laifen L1 Pro](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Juicpt&repository=ha-laifen-l1-pro&category=integration)
<!-- ha-marketplace:exclude-end -->

| HA 控件 | 功能 |
| --- | --- |
| 灯光 | 整灯开关，上下灯独立开关和亮度，共享色温 2900–5700 K |
| 场景 | 五个灯具预设、自由调节，以及用 HA 脚本保存的上下灯组合 |
| 功能 | 入座感应、按键提示音、亮度自适应、日光同行、智能夜灯、延时关闭 |
| 参数与诊断 | 夜灯起止时间、延时分钟、感应距离三档、保持时间 10–300 秒、固件及故障状态 |
| 灯具定时 | 读取、新建、编辑、启停、删除。支持开灯、关灯或开关时段 |

## 手动安装

1. 解压安装包，将其中的 `custom_components/laifen_l1_pro` 复制到 HA 配置目录的 `custom_components/`。
2. 重启 Home Assistant Core。
3. 打开「设置 → 设备与服务」。从发现的设备添加，或选择「添加集成 → Laifen L1 Pro」，填入灯具的 BLE 地址。
4. 设备页面显示相应实体。使用主机内置或 USB 蓝牙时，先确保灯具处于蓝牙范围内。遇到连接失败时，可先关闭手机徕芬 App 或断开 nRF Connect 与灯具的连接，再重试。

在「设置 → Marketplace」通过「从链接添加」加入 [Laifen L1 Pro 仓库](https://github.com/Juicpt/ha-laifen-l1-pro)，选择集成并下载。自定义仓库需要在 Marketplace 连接 GitHub。此仓库沿用 HACS 的集成目录和 `hacs.json` 分发规范，也可在 HACS 中将同一地址添加为自定义集成。

手动升级时，在 HA 配置目录替换完整的集成子目录并重启 Core，从原有设备条目继续使用。通过 Marketplace 安装的版本在集成页面选择更新。若页面尚未显示新版，可在菜单选「刷新信息」。安装后重启 Core。

[日常看板使用指南](docs/daily-dashboard.md)

[变更日志](CHANGELOG.md)

## 蓝牙连接

在「设置 → 设备与服务 → Laifen L1 Pro → 配置」切换连接模式。

| 模式 | 状态更新 |
| --- | --- |
| 持续连接（默认） | 保持蓝牙连接，接收灯具主动通知。 |
| 按需短连 | 控灯或手动刷新时尝试建连，回读后释放，App 可在空闲时接管。 |
| 间隔式短连 | 保留随时控灯和手动刷新，另按间隔短连回读。默认 60 秒，可配置。 |

设备页的「刷新灯具状态」也可由自动化调用 `button.press`。App 占用时，HA 保留最后确认的读数。间隔模式会在下一次成功回读后更新，两次顺利回读相隔约为设定间隔加一次短连耗时。

两种短连中，HA 的亮度步进和「上一选项／下一选项」按最近一次回读的值计算。刚用 App 或遥控器改过灯时，可先刷新再执行这些动作，或直接指定亮度和场景。

## 场景和定时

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

## 入座感应和智能夜灯

修改感应距离或保持时间前，先开启整灯和入座感应。距离可选 100、150 或 200 cm。若保持时间已获写入确认，灯具仍报告旧值，集成会在适用时补发一次当前距离，由灯具回读确认。若感应在此期间自动熄灯，重新开灯后可核对已保存的参数。

智能夜灯可设置开关和起止时间，支持跨午夜。在测试固件上，设定时段内通过 HA、灯具定时或灯杆按键开灯仍沿用原场景和亮度。当前版本提供夜灯参数的读写，灯具是否自动切换夜灯由固件决定。

## 许可

使用 [MIT License](LICENSE)。
