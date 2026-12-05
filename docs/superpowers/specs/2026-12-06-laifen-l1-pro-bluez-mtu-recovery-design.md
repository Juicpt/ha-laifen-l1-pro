# FL71 在原 HAOS 实例上的 BlueZ 修复设计

**状态**　已选择方案 A，现场验收使用原 HA 实例。本文和实施计划待确认，确认后开始编写补丁、构建和部署。

## 目标与证据

在当前 VMware 虚拟机、Intel 本机蓝牙 `8087:0036` 和同一盏 FL71 上，解决因重复 MTU 请求造成的 ATT 通道关闭，使 HA 短连能稳定回读状态。保留持续、按需和间隔三种连接模式，验收 App 接管、60 秒连续回读和自动化触发。

两个失败样本中，宿主机都在同一条 LE 固定 ATT 通道收到两个内容完全相同的 MTU 请求。两个样本的请求间隔分别为 9 和 12 微秒，首个响应均尚未发出。BlueZ 5.85 在此路径关闭 ATT 通道。底层连接仍可显示 `Connected=true`，服务发现失败路径也可设置 `ServicesResolved`。当 GATT 客户端已经失效时，BlueZ 在本地拒绝 `WriteValue`，宿主机的 HCI 记录没有发出的 `4102` 写包。 [宿主机 HCI 复查](../plans/2026-12-05-laifen-l1-pro-bluetooth-modes.md#haos-宿主机-hci-复查) · [BlueZ 5.85 ATT 接收](https://github.com/bluez/bluez/blob/5.85/src/shared/att.c#L1017-L1032) · [GATT 写入判定](https://github.com/bluez/bluez/blob/5.85/src/gatt-client.c#L972-L985) · [服务解析状态](https://github.com/bluez/bluez/blob/5.85/src/device.c#L3117-L3132)

上一轮本机连续回读为 2/10，八轮止于写 `4102`。宿主机此前还捕获到发生在 ATT 交换前的 HCI 断开原因 `0x3E`。本方案处理前一种失效，并在验收时单独记录后一种。重复请求的起点目前只能定位到宿主机接收侧，灯具、控制器或 VMware USB 直通路径的归因仍需更多证据。 [原实例连续十轮记录](../plans/2026-12-05-laifen-l1-pro-esphome-proxy-comparison.md#60-秒连续十轮回读) · [蓝牙控制器错误码](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/architecture%2C-mixing%2C-and-conventions/controller-error-codes.html)

## 已选方案

| 方案 | 取舍 |
| --- | --- |
| **A．定向修改 BlueZ** | 用户已选择。固定 HAOS、内核来源、控制器、灯具和集成版本，直接验证重复 MTU 请求的处理。原 VMware 虚拟机的 A 槽保留原系统，B 槽短期运行候选。 |
| B．更换本机 USB 控制器 | 可以对照控制器或 USB 直通路径，且需要额外硬件。作为已讨论的备选，本次验收使用现有 Intel 控制器。 |

搭建和验收分别使用编译环境和同一台原 HA。运行范围只有这台 HAOS OVA、原数据分区和本机蓝牙。HAOS 18.5 的发布范围为树莓派和 Yellow，BlueZ 5.88 的接收路径也仍会关闭存在未回复请求的 ATT 通道。 [HAOS 18.5 发布说明](https://github.com/home-assistant/operating-system/releases/tag/18.5) · [BlueZ 5.88 ATT 接收](https://github.com/bluez/bluez/blob/5.88/src/shared/att.c#L1053-L1068)

## 补丁边界

- 只在 BlueZ 5.85 的 LE 固定 ATT 通道处理第二个待回复请求。当前待回复与新收到的请求都须为内容完全相同的 `Exchange MTU Request`，请求体恰为 2 字节，MTU 在 BlueZ 既有的 23–517 范围内。
- 每笔原请求在回复前最多忽略一次这样的重复请求。原请求沿用现有处理和正常响应，重复项无额外响应。第三个请求、内容不同或长度异常的请求、其他请求类型，以及 EATT 或 BR/EDR，均沿用现有顺序判定。
- 去重状态属于当前通道。原响应实际发出或通道销毁时清理。对端回复 HA 发起的请求属于另一方向，该回复沿用出站事务路径。认证、配对和 GATT 写入权限沿用 BlueZ 原逻辑。诊断日志记录去重命中及连接阶段，仓库验收记录使用去标识化样本。 [BlueZ ATT 常量](https://github.com/bluez/bluez/blob/5.85/src/shared/att-types.h#L17-L36) · [蓝牙规范的异常请求处理](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core_v7.0/out/en/architecture%2C-change-history%2C-and-conventions/general-terminology-and-interpretation.html)
- 两个 HAOS 槽使用同一份 FL71 候选 `3c75d66a93de98c526d7681941998a1ec8d3312a` 与 HA Core 2026.12.0。短连共用 18 秒预算，确认释放后最多补连一次。轮询模式从上一轮结束后计 60 秒。现场挂出的候选集成属于验收配置，结束时恢复用户原版。 [短连事务说明](2026-12-05-laifen-l1-pro-short-session-recovery-design.md)

## 原 HA 实例的验收部署

最近一次只读检查显示 HAOS 18.4 OVA、内核 `6.18.58-haos`，A 槽已启动且状态为 good，B 槽未装可启动的版本。构建基线是 HAOS `18.4` 的 OVA 配置及该标签固定的 Buildroot，BlueZ 仍为 `5.85`。单独构建得到使用本次专用证书签名的 OVA RAUC 包。用户提供的编译机已通过 SSH 只读核对，为 x86-64 Linux，Docker 服务可访问，模式为 rootful，`/dev/loop0` 可见。BlueZ 单测和 OVA 构建在编译机的容器中执行，现场只运行原 HA。 [HAOS OVA 配置](https://github.com/home-assistant/operating-system/blob/18.4/buildroot-external/configs/ova_defconfig) · [HAOS 构建与签名](https://contributors.home-assistant.io/os/operating-system/build/)

维护前确认 VMware 控制台可登录、GRUB 可选择 A 槽。核对 VMware 快照或冷备份覆盖共享启动分区和所有 HA 数据盘，记录可还原点、磁盘及 USB 直通配置。把已完成的 HA 完整备份下载到原 VM 之外，核对文件校验和及恢复材料可用。另备份 FL71 原版文件、条目选项、实体和设备登记、自动化文件及灯光初始状态。HAOS 两个系统槽共用一个数据分区，更新包也包含共享启动分区的引导文件。控制台和两个层级的备份都是安装前的恢复条件。 [HAOS 更新与启动槽](https://contributors.home-assistant.io/os/operating-system/update-system/) · [18.4 更新包清单](https://github.com/home-assistant/operating-system/blob/18.4/buildroot-external/ota/manifest.raucm.gtpl)

先在 A 槽用固定集成候选记录最多十轮连续回读。至少取得一次重复 MTU、`4102` 拒写和释放时间一致的失败样本，再通过宿主机控制台和官方 RAUC 流程将已验签的 OVA 包装入未启动的 B 槽。A 槽只在本次启动临时信任测试证书，正式证书照常校验。B 槽镜像自身含测试证书，验收完成默认重新启动 A 槽。签名私钥保存在编译环境，宿主机只接收包和公钥证书。进入 B 后以运行中 `bluetoothd` 的校验和、活动槽、控制器和 Core 版本确认试验变量。 [官方自签名测试包安装方式](https://contributors.home-assistant.io/os/operating-system/update-system/#install-a-self-signed-build)

## 通过标准

### App 接管

保持集成启用，等待按需模式释放本机连接。徕芬 App 连接并实际改变色温，保持前台时确认 App 仍能控灯并记录 HA 刷新结果。随后彻底退出 App、保持手机蓝牙开启。HA 手动刷新的建连、握手和补连仍共用 18 秒预算。随后须收到匹配且校验有效的 `8103`，色温与灯具实际保存的值一致，并记录完整同步时间。

### 60 秒连续十轮回读

App 完全退出，手机蓝牙保持开启。用间隔式短连从第一个到期的轮询记录连续十轮，期间暂停对该灯的手动操作。每轮均须完成 `4102 → C102`、`4103 → 8103` 以及连接释放，状态回包须匹配灯具且校验有效。通过标准为 **10/10**，真实失败照计。D-Bus 属性用于对齐时间，HCI、BlueZ 处理和真实回包用于验证路径。具备去重命中并成功握手的 B 槽样本时，才确认现场命中了所修分支。

### 自动化触发

以最后一次有效色温作为基线，用只发验收事件的临时自动化测试。App 在轮询空档改色温并完全退出，三轮内由后台轮询读回新值，轨迹应显示正确的起止值及一次触发。再用至多三轮等到一份相同色温的有效回包，轨迹仍应只有一次，记录退出、回包和触发的实际时差。

## 回滚与结束条件

每次切槽启动给 HAOS 和 HA Core 5 分钟恢复窗口。进入健康的 B 槽后，现场试验上限为 30 分钟。B 槽启动或健康检查超时、控制器消失、其他已有蓝牙设备回归时立即回 A。无法从 B 正常调用 CLI 时，通过 VMware 的 GRUB 选 A。A 无法启动或共享启动分区、VM 配置异常时，保留当前盘状态后使用 VMware 级备份恢复。 [HAOS 回退启动槽](https://www.home-assistant.io/common-tasks/os/#changing-the-boot-slot-used-during-the-update)

A 在十轮内未复现目标故障时，保留对照记录，结束现场试验。B 取得 10/10 但未观察到去重命中时，记为回读达标、补丁机制现场证据不足。`0x3E` 导致读回失败时计入十轮结果，去重分支仍按自身证据判定。只涉及 FL71 的单项失败记入结果，健康检查通过且窗口有余时继续其余验收，结束后回 A。

回到 A 后恢复原集成文件、选项、灯光、手机设置和日志级别，清理临时验收自动化、授权及文件。比对原设备、实体登记和自动化配置，运行 `ha core check`，确认原持续连接收到 `4103 → 8103`。A 已启动但 HA 服务异常时，优先恢复受影响的配置和数据，使用 HA 备份作为恢复来源。只有 FL71 仍有此前的 `4102` 问题时，按前次恢复办法单独停用约 45 秒并重新启用一次，至多再观察三分钟，保留实际恢复结果。验收通过时也执行原环境恢复，B 槽保留为非活动候选。
