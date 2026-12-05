# FL71 ESPHome 主动蓝牙代理对照设计与验收计划

供确认。用原 HA 实例和同一盏 FL71 比较本机 BlueZ 与 ESPHome 主动 GATT 连接，判断代理能否稳定短连，并复测徕芬 App 接管及 App 改灯后由 HA 间隔回读触发自动化。

上一轮同一实例以 60 秒间隔完成十轮，本机 `hci0` 仅两轮收到有效状态，八轮在 `0x4102` 处报 `Not connected`。原实例已恢复持续连接。这组结果作为历史参照，本次 A、B 各采一组新数据。 [前次实测记录](../plans/2026-12-05-laifen-l1-pro-short-session-recovery.md#60-秒连续回读)

## 硬件与接入方案

| 方案 | 准备 | 适用情况 |
| --- | --- | --- |
| Wi-Fi ESP32 主动代理 | 支持 BLE 的 ESP32，例如常见的 ESP32-WROOM-32 开发板。准备 USB 数据线、给板子供电的 USB 电源，以及与原 HA 互通的 2.4 GHz Wi-Fi | 默认先复用手头的板，便于放在灯附近 |
| 有线 ESP32 主动代理 | 例如 Olimex ESP32-POE-ISO，准备网线和匹配的供电。有 802.3af PoE 交换机或注入器时，可用网线同时供电 | 灯附近有网线，或 Wi-Fi 路径不稳定时采用，减少代理上的 Wi-Fi 与蓝牙无线电共用 |

两种方案都要求代理支持主动 GATT 并报告可连接。设备已经刷好主动代理固件时，先核对其型号和版本。新板按型号使用 ESPHome 官方现成固件，经 USB 首刷，或使用 ESPHome Device Builder 编译板型对应的配置。ESP32 配置包含 `api:`、`esp32_ble_tracker:` 和 `bluetooth_proxy:` 下的 `active: true`。本轮使用该固件的默认 GATT 缓存和扫描参数，记录实际值。这次比较的是可用的完整连接路径，单独归因到缓存、控制器或 GATT 实现需要额外控制变量。 [ESPHome 主动代理配置](https://esphome.io/components/bluetooth_proxy/#configuration) · [官方可烧录板型](https://esphome.io/projects/?type=bluetooth) · [Olimex 硬件规格](https://www.olimex.com/Products/IoT/ESP32/ESP32-POE-ISO/open-source-hardware)

### 接入原 HA 实例

1. 给代理一个易辨认的名字，例如 `fl71-ble-proxy`，接入原 HA 能访问的局域网。供电接好后放在灯附近，记录实际摆放、网络方式、板型和固件版本。用有线官方固件时按板型说明接网线。 [ESPHome 代理安装](https://esphome.io/projects/?type=bluetooth)
2. 在原 HA「设置 → 设备与服务」认领发现的 ESPHome 设备。手动添加时选择 ESPHome，填代理的局域网地址，原生 API 默认端口为 `6053`，按固件配置在界面填写加密密钥。 [HA 的 ESPHome 接入](https://www.home-assistant.io/integrations/esphome/#configuration)
3. 打开「设置 → 连接性 → 蓝牙 → 适配器」。核对代理在线且支持主动连接，并检查代理日志或蓝牙诊断中的可用 GATT 连接槽。保留原 FL71 条目和实体。现有集成经 HA 查询可连接的 BLE 设备，由 HA 选择连接源。 [HA 蓝牙适配器](https://www.home-assistant.io/integrations/bluetooth/#configuration-options) · [现有适配器入口](../../../custom_components/laifen_l1_pro/adapter.py)

## 对照条件与路径证据

| 组别 | 目标路径 | 采样设置 |
| --- | --- | --- |
| A | HA → 本机 `hci0`／BlueZ → FL71 | 试验代理离线。保留原本机蓝牙，60 秒间隔观察连续十轮 |
| B | HA → 局域网 ESPHome 原生 API → ESP32 → FL71 | 代理在线。本机蓝牙默认保留，逐轮验证路径，60 秒间隔观察连续十轮 |

两个窗口使用同一 HA Core 版本、候选 `3c75d66`、原灯具条目和同一份候选文件校验和。下文日志设置依据原实例的 HA Core 2026.12.0。若实机版本有变化，先核对相应日志再开始采样。建连、握手和一次补连仍共用 18 秒，确认旧连接释放后才补连。采样期间手机蓝牙保持开启，徕芬 App 完全退出。测试人员暂停手动请求，并记录其他会操作 FL71 的定时或自动化。若有外部操作实际打断窗口，另开一组完整十轮。间隔由上一轮结束后起计，App 和即时操作另外计时。 [现有间隔调度](../../../custom_components/laifen_l1_pro/runtime.py)

### 如何确认确实走代理

1. 先在原 HA 的「工具 → 动作」用下面的动作临时提高日志级别。采样前执行一次独立的手动刷新，核对能看到带代理连接名的 GATT 请求与通知。HA 2026.12.0 会在日志级别变化时刷新 ESPHome API 客户端的调试开关。 [HA 的调试开关](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/components/esphome/manager.py#L1189-L1196) · [原生 API 日志实现](https://github.com/esphome/aioesphomeapi/blob/v46.30.0/aioesphomeapi/connection.py#L927-L946)

   ```yaml
   action: logger.set_level
   data:
     homeassistant.components.esphome.manager: debug
     aioesphomeapi.connection: debug
     bleak_esphome.backend.client: debug
     bleak_retry_connector: debug
     custom_components.laifen_l1_pro.runtime: debug
   ```

2. B 组按代理连接名和灯具地址筛选 HA 日志。一次通过样本应显示该代理向同一灯发出建连请求，返回已连接，随后向 `FF02` 对应的 GATT handle 发送 `BluetoothGATTWriteRequest`，并从同一代理收到 `BluetoothGATTNotifyDataResponse`。对短连确认 `0x4102 → 0xC102` 后，核对同一会话中的 `0x4103 → 0x8103`，按现有协议解帧，校验长度、校验和与灯具地址。发送断开请求后，用连接结果或代理记录确认灯具断开，再检查目标地址已从分配的连接槽移除。如失败发生在建连阶段，记录代理上的请求及错误，并核对当轮的连接槽没有残留。 [ESPHome API 消息字段](https://github.com/esphome/esphome/blob/2026.11.2/esphome/components/api/api.proto#L1785-L1947) · [既有状态解码](../../../custom_components/laifen_l1_pro/protocol.py)
3. 同步沿用上次针对 FL71 的 BlueZ D-Bus 监听。A 组用 `hci0` 的 `Connect`、`WriteValue` 和灯具状态通知作正向证据。B 组每一轮用代理日志作正向证据，同时核对 `hci0` 对该灯的 `Connect` 和 `WriteValue` 计数均为零。适配器列表、广播 RSSI 和实体数值作为旁证。 [上一轮 D-Bus 采样和轮次记录](../plans/2026-12-05-laifen-l1-pro-short-session-recovery.md#原-ha-实例回测)
4. 出现本机回退或采集不完整时，标明原因并保留该窗口。先检查代理摆放、可连接标志和连接槽，重新做手动验证。若仍无法得到纯代理窗口，先核对其他 Bluetooth 设备是否依赖 `hci0`，经确认后才在独立测试窗口通过 HA 暂停本地适配器条目，核对本地扫描源确实退出，再重跑完整十轮。结束即恢复该条目。若原实例无法单独暂停该适配器，则依靠逐轮证据判定结果，混路窗口保留为待复验。 [HA 本地扫描器的注册与卸载](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/components/bluetooth/__init__.py#L415-L444)

## 真机验收步骤

### 第一阶段 · 备份与本机对照

- [ ] 备份原集成目录并记录校验和、条目选项、设备登记、现有实体 ID、自动化文件校验和、灯光状态和场景。记下手机 App 可用状态。用 `3c75d66` 的运行文件打包，在原实例完成 HA 配置检查和一次加载，核对设备与实体仍可用。
- [ ] 试验代理离线。同一灯具设为间隔式短连 60 秒。采完 A 组连续十轮并保留失败。上一轮历史数据在报告中注明。

### 第二阶段 · 代理路径和连续回读

- [ ] 按选定板型接入代理。做一次独立手动刷新，取得上述路径、回包与断开证据。确认下一组开始前灯具已经释放。
- [ ] 保持间隔 60 秒。记下模式生效时刻，用连接记录和 `FL71 interval refresh could not complete` 日志对齐后台轮次，包括在选源前结束的失败。每轮记录时间、源、插件新会话次数、补连、型号握手、状态请求和有效回包、耗时、报错及释放结果。用连接器的新调用区分插件会话与库内部重试。
- [ ] B 组通过要求为同一段十轮全部有指定代理的路径证据、收到与该轮请求匹配的有效 `0x8103` 并释放连接。已确认轮询启动但未发现可连接广播，记为「失败，尚未选源」。HA 选中指定代理后 API 失败，记为「失败，选中代理后 API 报错」。按代理返回的连接结果或 GATT 记录，标出确实由代理尝试的建连、握手或回读失败。这些实际失败都保留在十轮分母内。发生本机回退、手动混入或采集器漏记时，记录为受干扰的窗口。另开的窗口从第一轮计数。

### 第三阶段 · App 接管、自动化与恢复

- [ ] **App 接管。** 切换为按需短连，用手动刷新从代理取得一次灯具确认的状态回读并确认释放。用已准备好的手机打开徕芬 App，在 HA 集成保持启用时连接并改一次共享色温。App 留在控灯页时，通过 HA 发一次手动刷新，记录实际结果与上次确认值。彻底退出 App 并保持手机蓝牙开启，再用 HA 手动刷新通过代理回读，核对 App 设置的色温和退出至有效同步的时间。
- [ ] **自动化。** 切回间隔式短连 60 秒，先取得一次有效后台回读，建立可确认的起始色温。创建只监听共享色温变化的临时状态自动化，排除 `unknown` 和 `unavailable`，动作仅发本次验收事件。在某轮释放后用 App 改色温并完全退出，手机蓝牙保持开启。从起始值开始连续留证，核对 App 改色温、退出、后台轮询发起、代理返回目标色温及自动化触发的时间顺序。用下一轮相同的有效读数确认轨迹数仍为一条。若 App 退出前已触发，重建起始值和轨迹基线后重做该项。退出后最多观察三个后台轮次，到限分别记录状态同步、触发或去重的未通过项。
- [ ] **恢复。** 清除临时自动化和监听，恢复日志级别、原运行文件、原模式与间隔、灯光状态和场景。若暂停了本地适配器，优先恢复。代理若为本轮新接入的试验设备，恢复拓扑时停用它自己的 ESPHome 条目。复用已接入的代理时，恢复其验收前状态。核对设备、实体 ID 和原有自动化与快照一致，实际获取至少一次恢复后的常规回读。采样结果与恢复检查做一个本地 `docs(qa)` 提交。
- [ ] **结果判断。** 分别报告 A 与 B 的成功轮数、错误阶段与实测延迟。完整验收要求 B 组十轮通过、App 在短连空闲时可控灯且退出后 HA 可回读，以及 App 改灯后的后台回读触发自动化一次。若 A、B 均稳定，保留结果作为当前条件下的对照。若 B 仍失败，用实际日志定位停在选源、原生 API、主动 BLE 建连、型号握手或状态通知的哪个阶段。

原始日志留在本机验收目录。进入仓库的结果仅使用代理与灯具别名，记录时间、帧类型、失败阶段及经确认的状态。
