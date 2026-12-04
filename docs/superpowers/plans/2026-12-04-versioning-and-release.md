# 徕芬 L1 Pro 版本维护与自动发布实施计划

> 建议方案。实施时按任务清单逐项验收，可使用 `superpowers:executing-plans` 或 `superpowers:subagent-driven-development`。

**目标** 维护者一次准备版本号和变更日志，推送 `vX.Y.Z` 标签后由 GitHub Actions 校验并发布，供 Home Assistant Marketplace 和 HACS 获取更新。

**实现方式** `git-cliff` 根据提交历史生成日志草稿，维护者审阅后与 `manifest.json` 一起提交。发布工作流从标签对应的提交读取版本信息，把 `CHANGELOG.md` 的对应小节作为 GitHub Release 正文。

**技术基线** `git-cliff 2.14.2`、GitHub Actions、GitHub CLI、`uv` 和 Python 标准库。集成验证用 `uv` 选择 HA Core `2026.12.0` 的 Python 基线 `3.14.10`，该 HA 版本最低要求 `3.14.2`。 [git-cliff 版本](https://github.com/orhun/git-cliff/releases/tag/v2.14.2) · [HA Python 基线](https://github.com/home-assistant/core/blob/2026.12.0/.python-version) · [HA 运行要求](https://github.com/home-assistant/core/blob/2026.12.0/pyproject.toml)

**设计依据** [发布流程](#发布流程)定义触发条件、版本一致性和日志来源。

## 方案选择

| 方案 | 适用条件 |
| --- | --- |
| **git-cliff + GitHub Actions 和 CLI（建议）** | 从现有 Git 历史生成草稿，支持 `feat:`、`fix:` 和仓库已有的 `Add …`、`Fix …` 风格。维护者选择版本，推送标签即触发发布。 [git-cliff 提交解析配置](https://git-cliff.org/docs/configuration/git/) |
| Release Please + 标签发布工作流 | 可用机器人维护版本 PR 和日志，再由标签流程发布。适合已有 Conventional Commits 和固定版本 PR 流程的仓库。 [Release Please 配置](https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md) |

现有 `v0.1.0`、`v0.1.1` 均有正式 Release，当前 `manifest.json` 版本是 `0.1.1`。两版沿用标签对应的仓库源码交付。首期继续使用这条安装路径。Marketplace 和 HACS 均通过已发布的 GitHub Release 识别版本。 [项目发布历史](https://github.com/Juicpt/ha-laifen-l1-pro/releases) · [Marketplace 发布说明](https://contributors.home-assistant.io/marketplace/guides/releases/) · [HACS 发布说明](https://www.hacs.dev/docs/publish/start/)

## 发布流程

| 步骤 | 操作与结果 |
| --- | --- |
| 准备版本 | 维护者选定目标版本和上一正式标签。从上一正式标签到当前 `HEAD` 生成日志草稿，同时更新 `custom_components/laifen_l1_pro/manifest.json` 的 `version`。 |
| 审阅 | 在同一提交中审阅 `manifest.json` 和 `CHANGELOG.md`，补充需要用户知道的兼容性、迁移步骤或已知限制。确认相应 HA 版本的加载和设备回读。 |
| 触发 | 合入主分支后，维护者在已审阅的提交上创建并推送单个 `vX.Y.Z` 标签。推送标签即触发发布。 [GitHub 标签推送事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#push) |
| 校验 | Actions 检查标签、集成版本和日志标题是否匹配，并对同一提交运行 HACS 与 Hassfest。 |
| 发布 | 全部检查通过后，GitHub CLI 使用已有标签和对应日志正文创建正式 Release。同一标签重跑时返回已有正式 Release。 [GitHub CLI 发布参数](https://cli.github.com/manual/gh_release_create) |

### 版本与日志约定

- 正式标签形如 `v0.1.2`，对应 `manifest.json` 的 `0.1.2` 和 `CHANGELOG.md` 中唯一的二级标题 `## v0.1.2`。此处的版本号是验收示例。
- `CHANGELOG.md` 按版本倒序维护。先根据既有 Release 补录 `v0.1.0`、`v0.1.1`，后续按需使用「新增」「修复」「兼容与迁移」「文档」分组。未分类的提交进入草稿，供维护者取舍。
- GitHub Release 正文取自标签提交中该版本的小节。和界面改版一起发布时，把实体分类对语音暴露及批量动作的影响记在「兼容与迁移」。 [日常控灯界面实施计划](2026-12-04-laifen-l1-pro-ui-optimization.md)
- `hacs.json` 的 `homeassistant` 记录最低支持的 HA 版本。当前基线为 `2026.12.0`，需要提升时以真实 HA 加载验证为依据。 [Marketplace 的版本要求](https://contributors.home-assistant.io/marketplace/guides/releases/#require-a-home-assistant-version)

## 文件与职责

| 文件 | 职责 |
| --- | --- |
| `CHANGELOG.md` | 用户可阅读的版本历史，也是发布正文来源。 |
| `cliff.toml` | git-cliff 日志模板和提交分组。 |
| `scripts/release.py` | 准备版本、校验标签和导出 Markdown 正文。 |
| `tests/test_release.py` | 检查版本同步、重复准备和发布前校验。 |
| `.github/workflows/validate.yml` | 提供原有 HACS、Hassfest 和发布流程可调用的验证入口。 |
| `.github/workflows/release.yml` | 标签触发，校验通过后发布到 GitHub。 |
| `docs/releasing.md` | 维护者指南，记录工具安装、命令、外部更新验证和失败处理。 |
| `AGENTS.md` | 发布流程验证后，按需维护长期协作约定及维护指南入口。 |
| `README.md` | 加一行「变更日志」链接。 |

## 重点回归场景

| 场景 | 预期结果 |
| --- | --- |
| 上次正式版之后同时有结构化和普通提交 | 两种提交都能进入新版本草稿，旧版本小节和人工编辑得到保留。 |
| `v0.1.2` 指向 `manifest.version` 为 `0.1.1` 的提交 | 校验失败，日志明确显示版本不匹配。 |
| 日志中相近的版本号或重复标题 | 只接受唯一的 `## v0.1.2`，正文有内容才进入发布。 |
| HACS 或 Hassfest 失败 | 发布 job 跳过，校验结果保留在 Actions。 |
| 发布已成功但网络超时，维护者重跑 | 查看并返回同一标签的已发布 Release，发布记录保持唯一。 |

## 分阶段提交

每个阶段的验证通过后及时提交。暂存范围和提交格式遵循 [仓库协作约定](../../../AGENTS.md#git-提交)。

| 阶段 | 提交标题 |
| --- | --- |
| 任务 1 验证版本脚本、日志草稿和历史条目 | `build(release): add version and changelog preparation` |
| 任务 2 在测试仓库验证标签触发、校验与重跑 | `ci(release): publish GitHub releases from tags` |
| 任务 3 核对维护指南、用户入口和需要更新的仓库规则 | `docs(release): document tag-based publishing` |

## 实施任务

### 任务 1　维护版本号与日志

- [x] 补录根目录 `CHANGELOG.md` 的两个历史版本。用 `cliff.toml` 生成 `## vX.Y.Z` 小节，映射 `feat`/`Add`、`fix`/`Fix`、`docs` 到对应分组，并保留其他普通提交供审阅。 [git-cliff 配置](https://git-cliff.org/docs/configuration/git/) · [git-cliff 生成指定范围日志](https://git-cliff.org/docs/usage/examples/)
- [x] 在 `tests/test_release.py` 写回归用例。用临时目录里的版本文件和模拟的 git-cliff 输出，覆盖旧版本保留、同版本重跑及一侧写入后重试。校验用例覆盖正确输出、错误版本、`v0.1.20` 与 `v0.1.2` 的区分，以及缺失、重复和空白日志。
- [x] 在 `scripts/release.py` 提供 `prepare VERSION --since PREVIOUS_TAG`。校验上一正式标签可从 `HEAD` 到达，目标版本高于上一正式版本、至少等于当前 `manifest.version`，并且目标标签尚未创建。用 `--tag-pattern` 精确匹配上一正式标签，配合 `--unreleased --tag vVERSION --strip all` 生成草稿，让历史范围以选定的正式标签为准。草稿生成并校验后更新 `manifest.json` 的 `version`，在 `CHANGELOG.md` 头部插入新小节。同一版本重跑时沿用已审阅的小节，并补齐中断时欠缺的文件更新。 [git-cliff 参数](https://git-cliff.org/docs/usage/args/)
- [x] 提供 `check --tag TAG --notes-file PATH`。校验标签是无前导零的 `vX.Y.Z`，并匹配当前 checkout 的 `manifest.version`。按完整标题取唯一小节，读取至下一个二级标题，将非空正文写为 UTF-8 文件。版本不匹配、日志缺失、重复或空白时返回非零并指出问题。
- [x] 运行 `python -m unittest discover -s tests -p test_release.py`。另在临时 Git 仓库用真实 git-cliff 从 `v0.1.1` 准备一个后续版本，确认普通提交和结构化提交均进入草稿，范围与选定的正式版本一致。

### 任务 2　推送标签自动创建 GitHub Release

- [x] 在 `validate.yml` 加 `workflow_call`，保留分支推送、PR 和手动校验，将标签发布校验交由新工作流调用。复用现有 HACS 与 Hassfest job。用 `uv` 选择 Python `3.14.10` 执行 `python -m compileall -q custom_components/laifen_l1_pro` 和版本脚本测试。目标 HA 版本变更时同步核对其 `.python-version` 与 `requires-python`。 [GitHub 可复用工作流](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) · [GitHub Actions 中使用 uv](https://docs.astral.sh/uv/guides/integration/github/)
- [x] 新增 `release.yml`，监听 `push.tags: ['v*']`，以 `github.event.created` 为入口条件，按标签设置并发组。校验 job checkout 触发提交，通过环境变量接收标签名称，以 `check` 检查标签、版本和日志，并确认打标提交已进入 `main`。下一 job 调用 `validate.yml`，发布 job 依赖上述两项成功。
- [x] 标签验证时将检出提交的 SHA 传给 HACS Action 的 `REPOSITORY_REF`，让 HACS 通过 GitHub API 读取同一个提交。 [HACS Action 上游实现](https://github.com/hacs/integration/blob/main/action/action.py#L119-L140)
- [x] 发布 job 在触发提交上重新生成正文文件，并核对远端标签仍指向该提交。只给此 job `contents: write`，使用 GitHub Actions 内置令牌。发布脚本通过 GitHub Releases API 查询同一标签，已有正式 Release 且正文一致时输出链接，遇到草稿、预发布或正文冲突时报告原因。确认可以发布后由脚本调用 GitHub CLI 创建 Release。 [GitHub Actions 内置令牌](https://docs.github.com/en/actions/tutorials/authenticate-with-github_token) · [Releases API](https://docs.github.com/en/rest/releases/releases#list-releases)
- [x] 用 actionlint 校验工作流。用本地裸 Git 仓库和模拟 GitHub API 演练正确标签、版本不匹配、同标签重跑、冲突记录和远端标签改指。
- [ ] 在 GitHub 测试仓库验证标签事件、HACS 与 Hassfest 失败时的 job 依赖，以及 GitHub API 实际创建和重跑结果。

### 任务 3　维护者指南与首次升级验收

- [x] 在 `docs/releasing.md` 记录工具版本、补丁和次版本选择、日志审阅、打标命令及真机检查。
- [x] 记录两类恢复操作。暂态失败在 Actions 重跑原标签的工作流。标签指向错误提交时，从上一正式发布重新准备，把尚未发布的日志归入新版本，再推送新标签。修复已发布版本时递增补丁版本。
- [x] 核对 `AGENTS.md` 的发布条款。按实际工作流更新长期约定，并链接 `docs/releasing.md`。
- [x] 在 README 加一行 `[变更日志](CHANGELOG.md)`。通过 README 能进入日志，维护者从 `docs/releasing.md` 可走完准备、校验和发布步骤。
- [x] 提交前运行 `git diff --check` 和对应验证命令。
- [x] 获授权后正式发布 `v0.2.0`，核对 GitHub Release、发行说明和公开源码包。
- [x] 在 HA `2026.12.0` 验收实例用正式源码包从 `v0.1.1` 原位更新，核对 Core 配置、集成版本和现有设备实体。
- [ ] 在客户端复查 Marketplace 与 HACS 的更新展示，并复验验收实例的灯具蓝牙回读。

## 本地验收记录

Python 3.14.10 编译和 15 项发布测试通过，包含日志代码块的回归。实际 git-cliff 2.14.2 在临时仓库生成了指定范围的说明，涵盖约定式提交和旧式提交。两份工作流通过 actionlint，本地核对了标签验证使用的 HACS 提交引用。

## v0.2.0 发布验收

- GitHub `main` 校验和标签发布均通过。Release 正文与仓库日志一致，公开源码包内 23 个集成文件逐个匹配标签提交中的 Git 对象。 [正式 Release](https://github.com/Juicpt/ha-laifen-l1-pro/releases/tag/v0.2.0) · [发布工作流](https://github.com/Juicpt/ha-laifen-l1-pro/actions/runs/47316234604)
- 原位更新后，HA Core 通过配置检查。本机集成版本为 `0.2.0`，21 个实体登记及自定义名称一致，设备详情页的「本灯总开关」显示在「控制」首行。
- Marketplace 刷新遇到 GitHub 限流，本次原位更新使用公开源码包。HACS 校验在发布工作流通过。验收实例重启后灯具蓝牙连接断开，设备状态回读仍待复验。
