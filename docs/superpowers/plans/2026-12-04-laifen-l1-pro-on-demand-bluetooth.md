# FL71 按需蓝牙连接实施计划

此文记录按需连接的早期实现。当前连接模式和启动行为见[蓝牙连接模式设计](../specs/2026-12-05-laifen-l1-pro-bluetooth-modes-design.md)。

## 目标与取舍

让使用徕芬 App 的用户可以在 HA 中选择按需连接。HA 启用条目时尝试读取一次设备状态。其后，控制、查询或主动刷新各自短连，在串行操作完成后释放蓝牙。按需模式的实体显示最近一次实际读取的状态。手机 App、遥控器或灯具本地定时造成的变化，在下一次操作或刷新时同步。持续连接模式供依赖实时通知的自动化使用，已有配置默认沿用此模式。 [HA 蓝牙数据读取](https://contributors.home-assistant.io/core/integrations/bluetooth-data/)

周期短连可以减少状态延迟，也会周期性尝试连接。按需模式以给手机 App 留出连接机会为优先，提供设备页「刷新灯具状态」按钮和可供自动化调用的 `button.press`。

## 分阶段提交

- [x] `feat(bluetooth): release FL71 links after on-demand transactions`。在现有 `LampClient` 事务锁内释放连接，保留已确认快照。用实际协议帧测试并发事务、失败后的快照以及持续连接的主动通知。
- [x] `feat(ha): add on-demand Bluetooth mode and status refresh`。通过 HA 选项流程切换模式，关闭按需模式下的后台重连。启动读取超时时从已有设备登记恢复身份，使刷新按钮可用。灯光和功能开关的切换动作以连接后新读到的状态为准。更新英文、简体中文和使用说明。 [HA 选项流程](https://contributors.home-assistant.io/core/integrations/options-flow/)
- [x] `fix(bluetooth): finish releasing cancelled FL71 transactions`。取消任务时在事务锁内完成断开，临时断开错误在本次操作内重试。旧动作无法重开已卸载的连接，连接器的中间重试和启动时较晚的读取失败均保留已确认回读。
- [ ] 用 HA 2026.12.0 对应的 Python 3.14.10 编译并运行全套测试。检查真实 HA 加载、原有实体 ID、短连操作回读和释放。徕芬 App 的并发与接管表现以真机实测为准。
