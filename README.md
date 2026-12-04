# Laifen L1 Pro for Home Assistant

通过本地 BLE 控制徕芬 L1 Pro（FL71）。以 Home Assistant Core 2026.12.0 为支持基线。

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

从公开 GitHub 仓库安装时，在「设置 → Marketplace」通过「从链接添加」加入仓库，选择集成并下载。Home Assistant 2026.12 的 Marketplace 沿用 `hacs.json` 分发规范。自定义仓库需要在 Marketplace 连接 GitHub。

手动升级时，在 HA 配置目录替换完整的集成子目录并重启 Core，从原有设备条目继续使用。通过 Marketplace 安装的版本在 Marketplace 的集成页面选择更新，安装后重启 Core。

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

用 `set_schedule_enabled` 启停已有条目，`delete_schedule` 删除选中的条目。夜灯使用独立的开始和结束时间，可填写跨午夜时段。修改感应距离或保持时间前，先开启整灯和入座感应。距离可选 100、150 或 200 cm。写入后等待灯具回读确认，可能需要几秒。若感应在此期间自动熄灯，重新开灯后可核对已保存的参数。

## 许可

使用 [MIT License](LICENSE)。
