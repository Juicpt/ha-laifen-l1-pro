# 仓库协作约定

本仓库交付徕芬 L1 Pro（FL71）的 Home Assistant 自定义集成。运行文件都在 `custom_components/laifen_l1_pro/`，使用说明见 `README.md`。

## 修改与验证

- 协议、蓝牙连接、状态回读与 HA 平台分别维护。写操作串行执行，以设备通知或重新查询的结果更新实体。定时操作按灯具当前列表分配 ID，并保留其他条目。
- 更新动作或实体时，同步检查 `services.yaml`、英文和简体中文翻译。用一次真实 HA 加载验证入口，并按改动范围检查状态回读。
- 提交前运行 `git diff --check` 和 `python -m compileall -q custom_components/laifen_l1_pro`。发布前检查 HACS Action 和 Hassfest，并核对目标 Home Assistant 版本。
- 测试记录使用去标识化示例。公开仓库收录安装运行文件、项目说明和发布校验配置。
- 更新版本时同步 `manifest.json`、发布说明及 GitHub Release 标签。按用户授权发布。
