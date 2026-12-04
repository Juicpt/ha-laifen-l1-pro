# 仓库协作约定

本仓库交付徕芬 L1 Pro（FL71）的 Home Assistant 自定义集成。运行文件都在 `custom_components/laifen_l1_pro/`，使用说明见 `README.md`。

## 修改与验证

- 协议、蓝牙连接、状态回读与 HA 平台分别维护。写操作串行执行，以设备通知或重新查询的结果更新实体。定时操作按灯具当前列表分配 ID，并保留其他条目。
- 更新动作或实体时，同步检查 `services.yaml`、英文和简体中文翻译。用一次真实 HA 加载验证入口，并按改动范围检查状态回读。
- 更新 `custom_components/laifen_l1_pro/frontend/device-page.js` 时运行 `node --test tests/test_device_page.mjs`。在目标 HA 的设备详情页确认布局和回读。前端以集成和实体翻译键识别 FL71 控件，复用原生 HA 卡片，遇到不兼容的设备页结构时保留原生实体列表。
- 提交前运行 `git diff --check` 和集成编译检查。发布前检查 HACS Action 和 Hassfest，并核对目标 Home Assistant 版本。
- 用 `uv` 显式选择目标 HA 使用的 Python 次版本。本地验证可用该维护分支的最新兼容补丁，发布验证以目标 HA 的 `.python-version` 为准，并核对 `requires-python`。当前 HA Core `2026.12.0` 的基线是 `3.14.10`，最低要求是 `3.14.2`。编译检查运行 `uv run --no-project --python 3.14.10 python -m compileall -q custom_components/laifen_l1_pro`，也可将 `--python` 指向同版解释器的路径。 [HA Python 基线](https://github.com/home-assistant/core/blob/2026.12.0/.python-version) · [HA 运行要求](https://github.com/home-assistant/core/blob/2026.12.0/pyproject.toml) · [uv 版本选择](https://docs.astral.sh/uv/concepts/python-versions/#requesting-a-version)
- 测试记录使用去标识化示例。公开仓库收录安装运行文件、项目说明和发布校验配置。
- 更新版本时，在同一提交同步 `manifest.json` 和 `CHANGELOG.md`。按用户授权推送正式标签，由 GitHub Actions 校验并发布。 [版本维护与发布](docs/releasing.md)

## Git 提交

- 多阶段任务在计划里列出提交边界。每完成一组可独立审阅和验证的改动，在相应检查通过后及时做本地提交。同一目的的小改动可合为一次提交。
- 新提交按约定式提交写标题，格式为 `type(scope): subject`，其中 `scope` 可省略。新增功能用 `feat`，修复用 `fix`，按内容选用 `docs`、`ci`、`test` 等类型。标题简述改动，破坏性变更用 `!` 或 `BREAKING CHANGE:` 标明，并说明迁移方式。 [Conventional Commits 1.0.0](https://www.conventionalcommits.org/zh-hans/v1.0.0/)
- 暂存前用 `git status --short` 和 `git diff` 核对改动，按文件或补丁选择本阶段的内容。提交前用 `git diff --cached` 检查暂存范围，并运行 `git diff --cached --check`。推送与改写共享历史按用户授权执行。 [Git 提交指引](https://git-scm.com/book/en/v2/Distributed-Git-Contributing-to-a-Project#_commit_guidelines)

## AGENTS.md 维护

- 仓库结构、运行约束、验证方式或发布流程等长期约定发生变化时，随相关改动更新对应段落，并清理过时指引。记录已经验证的入口、命令与约束。
- 任务步骤和本次验收结果维护在实施计划或工作记录中。安装用法和维护流程放在 `README.md` 或专题文档，仓库约定引用相应入口。
