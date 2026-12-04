# 版本维护与发布

## 准备版本

维护工具使用 [git-cliff 2.14.2](https://github.com/orhun/git-cliff/releases/tag/v2.14.2)生成日志草稿。用 [仓库验证约定](../AGENTS.md#修改与验证)中的 Python 版本运行脚本。当前 Home Assistant Core 2026.12.0 的基线是 Python 3.14.10。

1. 获取远端标签，确认上一正式版本。修复通常递增补丁版本，新功能通常递增次版本。准备版本时指定上一正式发布的标签，便于把尚未发布的提交全部纳入日志。
2. 在包含本次改动的分支运行准备命令。以下以从 `v0.1.1` 准备 `0.1.2` 为例。

   ```sh
   git fetch origin --tags
   uv run --no-project --python 3.14.10 python scripts/release.py prepare 0.1.2 --since v0.1.1
   ```

3. 审阅 `CHANGELOG.md` 的新小节，将提交摘要改成用户可理解的说明。把配置迁移、自动化影响和已知兼容条件放在「兼容与迁移」。重跑同一准备命令会沿用已有说明。
4. 检查 `manifest.json` 和日志版本，然后一起提交。标签推送前，完成目标 HA 的实际加载和改动范围内的灯具回读。最低支持的 HA 版本由 `hacs.json` 的 `homeassistant` 字段标明。

在发布前，可以用下列命令检查即将发布的提交。脚本核对版本并生成该版本的 Release 正文。

```sh
uv run --no-project --python 3.14.10 python scripts/release.py check --tag v0.1.2 --notes-file release-notes.tmp.md
```

## 推送标签

获授权后，在已合入 `main` 的审核提交上创建并推送本次标签。以下假设已检出该提交。

```sh
git tag -a v0.1.2 -m v0.1.2
git push origin refs/tags/v0.1.2
```

「Publish release」工作流会核对标签、集成版本和日志，运行编译、单元测试、HACS Action 与 Hassfest。全部通过后创建 GitHub Release，正文来自标签提交中 `CHANGELOG.md` 的对应版本小节。[GitHub Release](https://github.com/Juicpt/ha-laifen-l1-pro/releases)

发布后，在 Marketplace 和 HACS 核对可用版本和发行说明。使用测试 HA 从上一版原位升级，重启后确认原配置条目加载并能读取灯具状态。

## 处理失败

- 网络或平台暂时异常时，在 Actions 重跑原标签的工作流。已有同一标签、同一正文的正式 Release 会返回原链接。
- 标签指向版本或日志有误的提交时，从上一正式版重新准备，把未发布内容归入新的版本小节并推送新标签。
- 修复已经发布的版本时，递增补丁版本，重新执行发布准备和验证。
