# FL71 原 HAOS 实例 BlueZ 修复实施计划

> **执行流程**　用户确认两份文档后，按 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans` 执行离线任务。原实例的备份、切槽、验收和恢复在本会话用 `superpowers:executing-plans` 串行完成。每项结果有直接证据后勾选。

**目标**　在同一原 HAOS 实例验证 BlueZ 对重复 MTU 请求的修复，完成 App 接管、60 秒间隔连续十轮回读、自动化触发及恢复。

**架构**　BlueZ 修复与回归测试保存在独立的本地源码工作区，以一个 Buildroot 补丁构建签名 HAOS OVA 更新包。原 VMware 虚拟机在 A 槽采原版基线，在 B 槽运行候选，验收结束切回 A 槽。两槽共用同一份 FL71 集成候选和原实例数据。

**技术栈**　BlueZ 5.85、C/GLib、HAOS 18.4 OVA、Buildroot、RAUC、VMware、HA Core 2026.12.0、Python 3.14.10。

**设计**　[FL71 在原 HAOS 实例上的 BlueZ 修复设计](../specs/2026-12-06-laifen-l1-pro-bluez-mtu-recovery-design.md)。

## Global Constraints

- 现场只用原 VMware 虚拟机、同一盏灯及原本机 Intel USB `8087:0036`。固定 A/B 的 USB 直通、灯的位置、HA Core 和集成文件。
- BlueZ 5.85 固定为 `f6f6abf8d5ccf3c4bc42cf578c4ef7ab6c2ec9d9`，HAOS 18.4 固定为 `4a7dab478abc8f959c0fc2c24876d08282a3c060`，Buildroot 固定为 `30c038aa9ec8e65d483cf96426dfb8e1ecec8fe3`。
- FL71 固定为 `3c75d66a93de98c526d7681941998a1ec8d3312a`。建连、订阅、型号握手和补连共用 18 秒，释放后最多补连一次。60 秒从上一轮结束后计时。
- 现场写入 B 前确认 A 可启动、VMware 控制台和备份可用。两次切槽各有 5 分钟健康检查窗口，B 健康后试验上限 30 分钟。验收完成默认恢复 A 及原集成。
- 原始 HCI、SHA-256 明细、备份和构建产物只留工作目录或已授权存储。仓库记录去标识化结果，Git 提交只在本地。

## 文件与提交边界

| 文件或工作区 | 用途 |
| --- | --- |
| BlueZ 源码的 `src/shared/att.c`、`src/shared/att-incoming.h` | 在原接收和响应发送路径接入私有的入站请求状态。 |
| BlueZ 源码的 `unit/test-gatt.c`、`Makefile.am` | 用现有 GLib 测试程序覆盖状态转移，并把私有头文件加入源文件清单。 |
| HAOS 源码的 `buildroot-external/patches/bluez5_utils/5.85/0001-att-tolerate-one-duplicate-le-mtu-request.patch` | 只对固定 BlueZ 版本应用阶段一已验证的提交。 |
| 本仓库忽略目录 `.superpowers/sdd/2026-12-06-fl71-bluez-mtu-recovery/` | 保存本地证据及产物校验和。编译机连接信息使用当前会话的授权 SSH 配置。 |
| 本计划的现场验收记录 | 记录基线、候选十轮、App、自动化和回滚证据。 |

三个阶段分别在 BlueZ 本地源码、HAOS 本地源码和本集成工作树提交。暂存前核对 `git status --short` 和 `git diff`，提交前核对 `git diff --cached`、`git diff --cached --check` 及阶段验证结果。集成按 [AGENTS.md](../../../AGENTS.md) 验证。

## Review Focus

| 风险输入 | 对应验证 |
| --- | --- |
| 交错请求、格式异常或第三次重复误入例外 | 阶段一检查完全相同的 LE 固定通道 MTU 请求才可忽略一次。 |
| 收到出站请求的响应、响应发送失败或重新建连 | 阶段一核对清理点和跨连接状态隔离。 |
| A/B 槽、运行中 BlueZ 或配置数据不一致 | 阶段二比对包和签名，阶段三核对活动槽、运行二进制、Core、控制器和集成校验和。 |
| 系统能启动但蓝牙回归，或共享启动分区异常 | 阶段三限时检查、切回 A、验证 VMware 与 HA 两层备份的恢复路径。 |
| A 未复现、B 未命中分支或 `0x3E` 导致失败 | 阶段三保留真实样本，分别判定读回、修复机制和回滚结果。 |

---

## 阶段一 · 写回归测试并修复 BlueZ

**工作区**　固定 BlueZ 5.85 的独立本地源码工作区。该阶段产出可导出的一个提交，现场 HA 稳定运行。

**接口**　私有头文件声明 `struct att_incoming_request`、`enum att_incoming_action` 及两个内部入口。

- `att_incoming_request_receive(struct att_incoming_request *request, uint8_t channel_type, uint8_t opcode, const uint8_t *payload, size_t payload_len)` 返回 `ATT_INCOMING_ACCEPT`、`ATT_INCOMING_IGNORE_DUPLICATE` 或 `ATT_INCOMING_CLOSE`。调用方只在现有入站请求分支调用。
- `att_incoming_request_complete(struct att_incoming_request *request)` 在当前通道的响应发送成功后清理状态。通道建立时状态为空，通道销毁时随其释放。

- [ ] **核对源码与测试入口**　在用户指定的 Linux 编译机创建 BlueZ 工作区，校验上述 BlueZ 提交。用构建容器提供上游所需的 Autotools、GLib 和其他开发依赖。运行 `./bootstrap` 和 `./configure`，用 `make unit/test-gatt` 编译，跑一次 `./unit/test-gatt` 建立基线。
- [ ] **写回归用例**　在 `unit/test-gatt.c` 用现有的 `tester_add` 注册下列用例。构建可调用现有判定所需的私有测试入口，红灯阶段保留原来的关闭规则。

  | 用例 | 断言 |
  | --- | --- |
  | `/att/incoming/le-mtu-duplicate` | LE 固定通道第一条有效 MTU 请求接受，一条相同重复请求被忽略，原请求仍待回复，第三条触发关闭。 |
  | `/att/incoming/strict-overlap` | 不同 MTU、越界、错误长度、其他请求或非 LE 固定通道的重叠请求均触发关闭。 |
  | `/att/incoming/response-lifecycle` | 出站事务收到的回复和发送失败保留待回复状态。原响应发出后或新建通道时，可重新接受有效请求。 |

- [ ] **运行红灯**　用 `make unit/test-gatt` 构建，再运行 `./unit/test-gatt -p /att/incoming/le-mtu-duplicate`。旧判定在第二个相同请求处给出关闭结果，用例因预期忽略而失败。
- [ ] **实现兼容处理**　仅允许 `BT_ATT_LE` 固定通道上一条内容相同的待回复 MTU 请求。请求体须为 2 字节。用原有 MTU 范围常量，保存已检查的 MTU 值与一次去重标记。现有请求接收、关闭、发送与引用计数路径负责各自的清理。用原响应实际发送成功作为清理点。沿用 BlueZ 的可临时启用调试日志，命中时记录 `Ignoring one duplicate LE ATT MTU request`。
- [ ] **运行绿灯及既有回归**　运行 `./unit/test-gatt`。三个新增用例和驱动内原有 GATT 用例全通过。复核接收分支与响应发送分支的调用位置，确认现有未达条件的关闭路径仍在。
- [ ] **提交阶段一**　检查空白和暂存范围，提交 `fix(bluez): tolerate one duplicate LE ATT mtu request`。记录提交 ID 及红绿结果。

## 阶段二 · 构建并验签 HAOS OVA 候选

**消耗**　阶段一的 BlueZ 提交。**产出**　一份只供此窗口使用的 OVA `.raucb`、公钥证书、SHA-256 清单和候选 `bluetoothd` 校验和。

- [ ] **确认构建环境**　用同一台已验证 SSH、rootful Docker 和 loop 设备的编译机，核对普通用户能启动 HAOS 官方构建容器并使用 loop 设备。该检查完成后才进入打包，现场 A 槽继续运行。 [官方 HAOS 构建要求](https://contributors.home-assistant.io/os/operating-system/build/#what-you-need)
- [ ] **核对发布基线**　在独立 HAOS 源码工作区校验固定的 HAOS 和 Buildroot 提交。确认 `ova_defconfig`、内核来源和 BlueZ 包版本匹配原 HAOS 18.4 OVA。
- [ ] **导入一项补丁**　将阶段一的提交导出到表中固定的 BlueZ 5.85 补丁目录。在该版本的干净源码验证补丁可应用，复核 HAOS 其余差异仅为这项补丁。
- [ ] **生成签名包**　用 `scripts/enter.sh make O=output_fl71_ova ova` 构建。使用专用签名资料，私钥留在构建环境。正式运行的候选为 `output_fl71_ova/images/` 下的 OVA 更新包。
- [ ] **静态验证候选**　用构建工具 `rauc --keyring cert.pem info <候选包>` 检查签名、兼容目标和包版本。检查目标文件中的 BlueZ 构建及诊断标记，分别记录签名证书指纹、包和候选 `bluetoothd` 的 SHA-256。核对更新包中的共享启动分区文件和安装钩子。先得到可验证的签名包，再安排唯一的现场窗口。 [HAOS 安装包结构](https://contributors.home-assistant.io/os/operating-system/update-system/)
- [ ] **提交阶段二**　核对 HAOS 工作树仅含版本锁定的 BlueZ 补丁并检查暂存，提交 `build(haos): package the FL71 BlueZ fix for ova`。构建产物和签名资料留在受保护位置。

## 阶段三 · 原实例 A/B、三项验收与回滚

**消耗**　阶段二验签产物。**产出**　原实例逐轮证据、三项验收结论、原环境恢复证据。

### 3.1　检查恢复路径并取得 A 槽基线

- [ ] **核对原机**　用 `ha os info` 核对原 A 槽版本与 good 状态，核对 B 为未使用槽及 VMware 控制台可进入。用 `rauc status --detailed` 记录 A/B 和共享启动分区的映射，保存控制器与活动 Core 的版本证据。
- [ ] **验证恢复准备**　记录可用 VMware 恢复点及覆盖的共享启动、系统与数据盘，核对 USB 直通设置。把 HA 完整备份下载到 VM 之外，核对备份状态、文件校验和及恢复材料。另存 FL71 原集成文件的清单、条目选项、设备及实体登记、原自动化和灯光状态。恢复路径可用后再部署现场集成候选。 [HA 备份](https://www.home-assistant.io/common-tasks/general/#backups)
- [ ] **固定集成候选**　复用原验收的 24 文件归档，SHA-256 为 `c6357deff8d17f406b73ece799cfaaf39a8fd5aa60d411f83986865931c3beea`。如需重新打包，用 `git -c core.autocrlf=false archive` 从 `3c75d66a93de98c526d7681941998a1ec8d3312a` 归档 `custom_components/laifen_l1_pro`，逐文件对照 Git 内容后记录本次归档校验和。运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests` 和 `uv run --no-project --python 3.14.10 python -m compileall -q custom_components/laifen_l1_pro`。安装到原数据分区的集成目录，`ha core check` 后正常重启 Core，核对 24 个文件及原实体。
- [ ] **记录 A 槽自然故障**　通过 VMware 控制台进入原 HAOS 宿主机，启动只针对 FL71 的 HCI 与 D-Bus 监听，使用已有的 `fl71_hci_monitor.go` 或等效的只读监听。App 完全退出、手机蓝牙开启，设置间隔模式 60 秒，从首轮记录最多十轮。至少留存一轮重复 MTU 和 `4102 Not connected` 对齐的样本，附旧连接释放结果及 A 槽运行 `bluetoothd` 的 SHA-256。十轮均未复现目标时转 3.4 恢复。

### 3.2　装入 B 槽并核对运行版本

- [ ] **确认安装对象**　核对传入的签名包、公钥证书和阶段二清单。在 VMware 控制台按官方流程创建本次启动的临时 RAUC 信任副本，保留原正式根证书。以受保护路径的已验签包交给 `rauc install`，核对目标是未启动的 B 槽，A 仍为恢复版本。 [官方自签名测试流程](https://contributors.home-assistant.io/os/operating-system/update-system/#install-a-self-signed-build)
- [ ] **验证首次启动**　正常重启进入 B。5 分钟内核对 HA Core 和原设备可用。核对活动槽、内核、Intel 控制器与候选集成文件。通过运行中 `bluetoothd` 的二进制校验和确认候选已生效。任一健康门槛未通过转 3.4。
- [ ] **对齐候选证据**　从健康确认起计 30 分钟。重新启动同样的目标监听，临时启用 BlueZ 诊断输出，记录去重命中、HCI、D-Bus 和状态回复。运行采样结束后还原日志级别。

### 3.3　按三项标准在 B 槽验收

#### App 接管

- [ ] 切按需短连，先读到一个有效基线并确认连接释放。用 App 改一次色温，核对灯的实际变化及 App 前台时的 HA 刷新结果。彻底退出 App 并保持手机蓝牙开启。手动刷新时，核对建连、握手和补连共用 18 秒预算，再核对 `8103` 与灯具实际值一致并释放连接。记录 App 退出到回包的实测时间。

#### 60 秒连续十轮回读

- [ ] 切间隔式短连并保存 60 秒，从首次到期轮询起采满十轮。App 全程退出。逐轮记录 HCI 阶段、去重日志、模型握手、状态校验、补连次数、耗时和最终释放。通过门槛为 10/10。若 `0x3E` 导致整轮未获得有效回包，计一次失败并和 ATT 失败分开记录。10/10 但没有匹配的去重样本时单独记录机制证据不足。

#### 自动化触发

- [ ] 以最后一次有效色温创建临时自动化，状态触发只看共享色温，排除 `unknown`、`unavailable` 及空的起止状态，动作仅发验收事件。App 改一次值并完全退出。三轮内核对一次实际回读与一条轨迹，再在至多三轮内核对一次相同值的回读以及轨迹数仍为一。

### 3.4　恢复原环境并提交证据

- [ ] **回到 A**　验收完成、试验窗口到期或遇到系统回归时保存可得证据，在可用的 HA 上结束临时自动化。若当前已在 A，直接恢复环境。B 的 HA 可用时，核对目标 A 后执行 `ha os boot-slot A`。B 无法操作时用 VMware 控制台选择 GRUB 的 A。A 在 5 分钟内无法启动或共享启动分区异常时，用预备的 VMware 恢复点回到原系统，保留当前盘供核对。 [HAOS 启动槽操作](https://www.home-assistant.io/common-tasks/os/#changing-the-boot-slot-used-during-the-update)
- [ ] **恢复 HA 和灯具**　清理临时规则与采集，恢复关联系统配置、原版集成文件和持续连接模式，复核灯光及手机设置。比对条目、实体、设备、自动化和原 RAUC 正式信任。A 已启动但 HA 服务异常时，用 HA 备份恢复受影响的数据。仅 FL71 复现原握手问题时，单独停用约 45 秒并启用一次，至多再观察三分钟。以 `ha core check` 和原持续连接的真实 `4103 → 8103` 核对恢复，记录实际结果。
- [ ] **记录并提交**　留下 A/B 二进制身份、匹配的自然样本、三项结果、十轮逐项及原实例恢复证据。独立复核各阶段实际提交和差异，暂存本计划中的去标识化结果，提交 `docs(qa): record FL71 BlueZ same-instance acceptance`。
