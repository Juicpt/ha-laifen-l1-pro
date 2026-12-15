# FL71 原 HA 正式部署与 v0.3.0 实施计划

> **执行方式**　用户确认本计划后，使用 `superpowers:executing-plans` 或 `superpowers:subagent-driven-development` 逐项执行。原 HA、手机和槽位操作在本会话串行完成。离线准备可委派，发布前独立审查候选和验收证据。

**目标**　让原 HA 先长期运行已验收的 B 槽，再以同一实例的官方 A 槽回归作为公开发布 `v0.3.0` 的门槛。

**架构**　A 槽保留官方 HAOS，B 槽复用已签名的 BlueZ 候选。两个槽共用原 HA 数据，切槽和 FL71 插件回退各自验证。公开标签只指向经过 A 真机回归和 B 日常验证的集成。

**技术栈**　VMware、HAOS 18.4 OVA、RAUC、Home Assistant Core 2026.12.0、Intel 本机蓝牙、BlueZ 5.85、Python 3.14.10、uv、GitHub Actions。

**设计**　[已确认的正式部署与发版设计](../specs/2026-12-06-laifen-l1-pro-production-deployment-design.md)。

## Global Constraints

- 仅使用原 HA 实例。TTLock BLE 的 `disabled_by` 全程须为 `user`。每次换槽、重新加载配置或恢复后实查此标志。
- B 槽先使用集成 `3c75d66a93de98c526d7681941998a1ec8d3312a` 和已经写入的镜像。验收时的 `bluetoothd` SHA-256 为 `450b0b1ecf1780c686fea05a20b0575827687abcabf10afa8f8a62f3293c8326`。
- 两个维护窗口均使用原 Core 和控制器。每次切槽从重启起给五分钟恢复健康。B 运行时，HAOS 更新会写入 A，系统升级放入以后单独的维护窗口，保持更新提醒。[HAOS 启动槽与更新](https://contributors.home-assistant.io/os/operating-system/update-system/#boot-slots)
- 短连建连、握手、补连共用 18 秒，确认释放旧连接后最多补连一次。60 秒从上一轮结束后计，接管时的竞争探针与十轮定时采样分开。
- 公共集成保持默认持续连接，按需和间隔式短连为可选配置。仓库发布流程及 HA 版本下限沿用现有 `hacs.json` 和校验工作流。
- 写计划与部署、发版是不同的确认节点。计划当前所有步骤待执行。合入公开仓库并推送正式标签以覆盖该操作的用户授权为准。

## 文件与证据

| 路径或产物 | 用途 |
| --- | --- |
| `custom_components/laifen_l1_pro/manifest.json`、`CHANGELOG.md` | 阶段二同一提交将集成版本与发行日志准备为 `0.3.0`。 |
| `scripts/release.py`、`tests/`、`.github/workflows/validate.yml`、`.github/workflows/release.yml` | 复用现有版本工具、单测和发布校验。 |
| `.superpowers/sdd/2026-12-06-laifen-l1-pro-bluez-mtu-recovery/` 与 `.superpowers/sdd/2026-12-06-laifen-l1-pro-retake-acceptance/` | 复用前者的采集和协议核对工具，后者的 `summarize-rounds.py` 按轮汇总。 |
| 本计划的「实施记录」 | 每阶段记提交、槽位、通过条件、去标识化逐轮结果、回滚和发布结果。 |
| 工作树受保护目录 `.superpowers/sdd/2026-12-06-laifen-l1-pro-production-deployment/` | 保存两版原始集成归档、发版候选、逐文件校验清单、原始采集和恢复核对材料。执行前验证 Git 忽略规则，必要时用同等保护的仓库外目录。 |
| 宿主机受保护临时目录 `/mnt/data/.fl71-production-deployment-20261206/` | 暂存 FL71 文件和目标采集，限制权限。完成每个维护窗口后核对本地证据副本并清理本次临时数据及授权。 |
| 宿主机 `/mnt/data/supervisor/homeassistant/custom_components/laifen_l1_pro/`（Core 内为 `/config/custom_components/laifen_l1_pro/`） | 原位更换的集成目录。以完整文件树核对，保留原条目和实体 ID。 |

Git 提交前运行 `git status --short`、`git diff --check` 和 `uv run --no-project --python 3.14.10 python -m compileall -q custom_components/laifen_l1_pro`，按下面的阶段范围暂存，再检查 `git diff --cached` 与 `git diff --cached --check`。用户名、设备地址、凭据、备份和原始包仅在授权环境中使用。[仓库协作约定](../../../AGENTS.md)

## Review Focus

| 风险 | 核对位置 |
| --- | --- |
| A、B 都显示 18.4，启动槽与默认槽可能暂时不一致 | 任务 2 核对 RAUC 两项、good 状态与 B 二进制摘要。 |
| 两槽共用数据，切槽后可能带着试验版集成或连接选项 | 任务 1 保存分项清单，任务 5 按 B 日常清单恢复并实读。回滚时分别核对系统槽和集成。 |
| HA 属性仍显示已连接，或界面显示历史状态 | 任务 3 与任务 5 对齐有效 GATT 回包、实体新值和 HCI 断开。 |
| 已知重复 MTU 条件可能未在 A 槽本轮触发 | 任务 5 单列 MTU 观察结果并按用户行为判定，同步记录 `4102`、`0x3E` 和补连。 |
| 合入后的文件和已验收的候选漂移，或者标签触发了失败的工作流 | 任务 6 对比发版范围、核对远端标签解引用和同一提交的 Actions 结果。 |

## 阶段一 · 原 HA 上线 B 槽

### 任务 1 · 保存可回滚的 A 和已验收的 B 产物

**输入**　原 HA、已验收提交和[上轮复测](2026-12-06-laifen-l1-pro-release-retest.md)。**产出**　维护前 A 的恢复点、状态清单和可验的 B 集成归档。

- [ ] 从 VMware 控制台核对原机和 GRUB 的 A 入口。优先使用控制台获取宿主机权限。采集需要 SSH 时，沿用本次维护窗口的官方 HA 授权和临时专用公钥，结束后撤销并验证只为本窗口启用的调试端口已关闭。
- [ ] 用 `ha os info`、`ha core info`、`rauc status --detailed` 核对 A 当前启动且 good、B 已存在、无待切换的 HAOS 更新。核对官方 A 的 `bluetoothd` 和 RAUC keyring 摘要并记作 A 对照。
- [ ] 核对 TTLock 条目继续禁用。只读确认 `.storage/core.config_entries` 中该 TTLock 条目 `domain=ttlock_ble`、`disabled_by=user`。记录 FL71 原条目的版本和选项、实体与设备 ID、用户自动化、灯和手机初始状态及同控制器上日常使用的其他 BLE 功能。用一次真实 `4103 → 8103` 给原版 A 留基线。
- [ ] 创建覆盖共享引导、A/B 与全部数据盘的 VMware 恢复点。创建 HA 完整备份，选择下载加密副本并存到 VM 外，核对文件 SHA-256 和恢复材料。保存原 FL71 文件完整副本和清单，单独保留原选项及自动化校验信息，供有范围的回退。[HA 备份流程](https://www.home-assistant.io/common-tasks/general/backups/#downloading-your-local-backups)
- [ ] 用 `git archive --format=tar` 从 `3c75d66a93de98c526d7681941998a1ec8d3312a` 归档 `custom_components/laifen_l1_pro`，保存归档摘要和逐文件清单。传输后重新比较摘要和文件，对照结果一致方可换入。

### 任务 2 · 安装已验收集成并选择 B

**输入**　任务 1 的 A 恢复点及 B 归档。**产出**　B 当前启动且为默认，Core 和 FL71 准备好进入验收。

- [ ] 在同一文件系统暂存并核对候选目录，保留原目录的可恢复副本后换入完整文件树。执行 `ha core check`，预期成功。若替换或检查失败，立即换回原目录并重新检查，按任务 1 验证原机服务和灯回读。
- [ ] 从已核对的原机执行 `ha os boot-slot B`，等待这次切槽触发的重启。五分钟内用 `ha os info`、`rauc status` 核对 `Booted from` 和 `Activated` 都是 B、boot status 为 good。对宿主机 `bluetoothd` 的 `/proc/<PID>/exe` 运行 `sha256sum` 并比对部署摘要，再核对 Core 2026.12.0、Intel 控制器、集成文件清单和 TTLock 禁用标志。
- [ ] 若 B 缺失、身份不符、五分钟内未恢复、Core 或蓝牙有实质回归，执行本计划的回滚步骤并记录实测结果，保留 A 的日常运行。已安装镜像缺失时单独评估重新部署。

### 任务 3 · 完成 B 的现场验收并进入日常运行

**输入**　任务 2 的健康 B。**产出**　带证据的 B 日常基线及第一阶段提交。

- [ ] 启动 FL71 目标 D-Bus 和 HCI 采集。复用已验收工具 `fl71_hci_monitor.go`、`qa_local_trace.py` 和 `summarize-rounds.py`，按维护窗口单独保存捕获。记录从第一次到期轮询前的时间边界，确保手动、App 和自动化探针独立计时。[采集及验收口径](2026-12-06-laifen-l1-pro-bluez-mtu-recovery.md)
- [ ] **App 接管。** 在按需短连使用原生「刷新灯具状态」读到有效基线，确认 HCI 释放。让徕芬 App 接管并改一次色温，前台期间记录 HA 单次刷新及 App 是否仍能控灯。完全退出 App、手机蓝牙保持开启后，手动刷新须读到 App 保存的值并释放。分别记录接管、退出至实际回包和蓝牙断开时间。
- [ ] **60 秒连续十轮。** 设为间隔式短连 60 秒。先做一次计时间隔内的显式控灯，确认立即尝试连接并回读该值，待其释放后开始独立的定时样本。App 已退出，十轮期间暂停手动操作。每轮须有 `4102 → C102`、校验有效的 `4103 → 8103` 和匹配的 HCI 断开完成。从 D-Bus 断开请求到 HCI 释放按约 10 秒窗口核对，迟到、缺包或缺释放均计失败。记录轮次、时间、补连次数、`0x3E` 和 MTU 样本，门槛为 **10/10**。

  执行 `uv run --no-project --python 3.14.10 python "$Fl71RetakeTools/summarize-rounds.py" "$Fl71TraceTools" "$Fl71WindowDir/dbus.log" "$Fl71WindowDir/lamp.btsnoop" "$Fl71PollStart" --before "$Fl71PollEnd"`。前两个变量分别指向上述复测与 BlueZ 工具目录，`$Fl71WindowDir` 指向本轮采集目录，起止值为标记的 Unix 秒。预期恰好十个 `ok=true` 轮次和十个独立的 `hci_complete_at`，与原始证据对齐。

- [ ] **自动化触发。** 用当前真实色温作为基线，创建一条只发验收事件的临时规则。触发实体为本灯共享色温，期望可用数值变化后发出 `fl71_production_acceptance`，保留旧值和新值。App 在轮询间隙改色温后退出。下一次成功定时回读须带来一次匹配的轨迹和事件，再用一轮同值的真实回读验证轨迹仍只有一次。
- [ ] 复查用户实体、自动化与任务 1 清点的其他在用 BLE 功能。实际回归触发回滚。记录窗口内无法触发的功能。移除临时规则，恢复灯与手机初始设置，保留 B 为默认和间隔式短连 60 秒。校验采集副本后结束诊断并撤销临时管理员授权及宿主机 SSH 公钥。用常规日志和实际使用观察上线首日。
- [ ] 将 10 轮、三项测试和清理结果写入本计划，提交 `docs(qa): record FL71 B-slot rollout`。给日常维护留下 A 回滚入口。以后升级 HAOS 时按已确认设计在独立窗口评估官方版，仍需补丁时从官方 A 装入重新验签的 B 候选。通过阶段一门槛后才安排官方 A 的发版维护窗口。

## 阶段二 · 准备发版文件并在官方 A 槽回归

### 任务 4 · 固定待发候选

**输入**　阶段一上线结果、远端上一正式版。**产出**　可关联到提交和逐文件校验清单的 `0.3.0` 候选。

- [ ] 执行 `git fetch origin --tags` 和 `gh release view --json tagName,isDraft,isPrerelease`，确认最新正式版仍为 `v0.2.0`。用 `git merge-base --is-ancestor v0.2.0 HEAD` 核对历史，用 `git tag --list v0.3.0` 和 `git ls-remote --tags origin refs/tags/v0.3.0` 确认两处查询都为空。远端基线有变化时按实际历史重新核对版本范围。
- [ ] 使用仓库指定的 git-cliff 和 `uv run --no-project --python 3.14.10 python scripts/release.py prepare 0.3.0 --since v0.2.0`。审阅 `CHANGELOG.md`，说明默认持续连接、两种可选短连、App 占用时的状态时效及主机兼容条件。同步检查 `manifest.json` 为 `0.3.0`。[版本维护说明](../../releasing.md#准备版本)
- [ ] 运行 `uv run --no-project --python 3.14.10 python -m unittest discover -s tests` 和集成编译检查。运行 `uv run --no-project --python 3.14.10 python scripts/release.py check --tag v0.3.0 --notes-file "$Fl71NotesFile"`，其中 `$Fl71NotesFile` 为受保护目录内的 `v0.3.0-notes.md`。预期单测全通过，校验生成本版说明。
- [ ] 将 `manifest.json` 与 `CHANGELOG.md` 合在 `chore(release): prepare v0.3.0` 提交。记录候选提交 SHA，以 `git archive --format=tar` 从该 SHA 生成发版集成包和逐文件清单；同时准备精确的 `v0.2.0` 标签文件树用于升级对照。

### 任务 5 · 官方 A 回归后恢复 B

**输入**　任务 4 的候选及 `v0.2.0` 归档、正常运行的 B。**产出**　标准环境的逐轮证据、发布门槛结论及恢复 B 的证据。

- [ ] 单独约定原机维护窗口，确认 B 是当前和默认槽，备份此时的 B 集成、选项、自动化、实体与灯状态，保留 A 恢复点和当期异机 HA 备份。核对门锁禁用，把 FL71 临时切为持续连接，让 A 启动时先从持续模式加载。
- [ ] 用 `ha os boot-slot A` 切入官方 A，按任务 2 的五分钟窗口核对 A 当前启动且为默认、原版 `bluetoothd` 和 RAUC keyring 与任务 1 对照一致。故障时按回滚步骤使 B 日常服务恢复。
- [ ] 原位换入 `v0.2.0` 标签文件，并使用任务 1 的 FL71 原选项。保持原 HA 配置条目、设备、实体和用户自动化，核对正式前版可加载并从灯回读。旧选项只能恢复同一 FL71 条目，使用 HA 配置入口；需要恢复受限存储时先停 Core、备份并核对只改变目标条目的 `options`，确认 TTLock 标志与其他条目一致后启动 Core。
- [ ] 原位换入任务 4 的精确候选，校验全文件清单，运行 `ha core check` 后重启 Core。验证升级后的默认持续连接、实际控灯和回读，以及既有实体 ID、条目和用户自动化延续。再次核对最低 HA 版本由 `hacs.json` 保持为 `2026.12.0`。
- [ ] 在 A 重做任务 3 的 App 接管、间隔内显式控灯、60 秒 **10/10** 回读和单次自动化触发，用同一验收口径。单独记是否自然观察到重复 ATT MTU 请求。按实际回读和释放判断通过，未观察到时在验收记录注明覆盖范围，发行说明仍保留已知主机兼容性。
- [ ] 无论验收结果如何，结束时清理临时规则、恢复灯和手机，原位恢复 B 的集成和 60 秒配置。执行 `ha os boot-slot B`，核对 B 当前及默认启动、原 B 文件和运行摘要、实读及 TTLock 禁用。核验采集证据后撤销临时授权。
- [ ] 把结果写入本计划并提交 `docs(qa): record FL71 stock A release gate`。若出现回读或释放失败、条目迁移回归或自动化异常，记录失败证据，原机继续使用已通过的 B 组合，公开发布停在该门槛，待原因查明和复测。

## 阶段三 · 通过门槛后发布 v0.3.0

### 任务 6 · B 核验拟发文件、审核合入和标签

**输入**　通过 A 回归的候选提交和证据，以及 B 的日常备份。**产出**　在 `main` 上与已验收文件相符的正式标签、公开 Release 和两种分发确认。

- [ ] 在恢复好的 B 原位安装任务 4 候选，运行 `ha core check` 后重启 Core，复查 60 秒配置、实际定时回读和 HCI 释放。结果通过才把它作为 B 的日常集成版本。失败时恢复该次安装前的 B 集成和设置并验证真机回读，阻止发布。
- [ ] 独立审查整条发版分支，包含阶段一和阶段二证据、迁移、自动化、版本及发布差异。取得 Python 编译及单测、HACS Action、Hassfest 的通过结果。确认发行说明覆盖宿主机兼容范围。
- [ ] 在授权范围内把通过审核的内容合入 `main`，再 `git fetch origin`。把经过验证且已进入 `origin/main` 的待标提交记为 `$Fl71TagCommit`，任务 4 的候选记为 `$Fl71CandidateCommit`。要求 `git merge-base --is-ancestor "$Fl71TagCommit" origin/main` 返回 0。执行 `git diff --exit-code "$Fl71CandidateCommit" "$Fl71TagCommit" -- custom_components/laifen_l1_pro/ CHANGELOG.md hacs.json scripts/release.py .github/workflows/ tests/`。合入后有影响发布或运行的差异时，按范围重跑相应门槛，以实际通过的文件为准。
- [ ] 获公开发布授权后，确认本地与远端标签仍可用，执行 `git tag -a v0.3.0 "$Fl71TagCommit" -m "v0.3.0"` 和 `git push origin refs/tags/v0.3.0`。用 `git ls-remote --tags origin 'refs/tags/v0.3.0^{}'` 核对远端标签解引用指向该提交。
- [ ] 用 `gh run list --workflow release.yml --commit "$Fl71TagCommit" --event push --json databaseId,headBranch,headSha,status,conclusion,url` 找到 `v0.3.0` 的运行，按其运行 ID 执行 `gh run watch "$Fl71ReleaseRun" --exit-status`。要求现有标签流程成功，再用 `gh release view v0.3.0 --json tagName,isDraft,isPrerelease,url` 确认正式版。网络或平台暂时异常按原标签重跑；标签内容错误按仓库发版规程另行修正版本。[GitHub CLI 工作流检查](https://cli.github.com/manual/gh_run_watch) · [失败处理](../../releasing.md#处理失败)
- [ ] 分别核对 Marketplace 与 HACS 显示 `0.3.0` 和对应发行说明，并核对 B 的日常状态。将 Actions 与 Release 链接和实际分发结果写入本计划，提交 `docs(qa): record FL71 v0.3.0 distribution`。该验收记录作为后续文档提交，已发布标签保持指向发布时的提交。

## 回滚步骤

1. **B 上线失败时回 A。** HA CLI 可用则执行 `ha os boot-slot A`。否则由 VMware 控制台从 GRUB 选择 A。五分钟内核对 A 已启动且为默认、官方 BlueZ、控制器及 Core。切槽后另外恢复任务 1 备份的 FL71 文件与原选项，运行 `ha core check`，确认既有实体、用户自动化、TTLock 禁用和实际 `4103 → 8103`。两槽共享数据，原目录替换和选项恢复须各有核对。[HAOS 数据分区](https://contributors.home-assistant.io/os/operating-system/partitions/#data-partition)
2. **A 回归失败时回日常 B。** 使用任务 5 开始时的 B 文件、选项和灯状态，保留 A 槽官方系统和失败证据。HA CLI 可用时执行 `ha os boot-slot B`，否则由 VMware 的 GRUB 选择 B。按任务 5 核对默认槽、文件、门锁标志和真实回读。公开标签暂缓。
3. **两槽或共享引导异常。** 先保存当前虚拟磁盘和可取得的最新异机 HA 备份，再用已核对的 VMware 恢复点恢复共享引导及系统。用合适的 HA 备份恢复必要用户数据，核对 TTLock 禁用、Core 及灯实际回读。[HA 备份恢复](https://www.home-assistant.io/common-tasks/general/backups/#restoring-a-backup)

B 日常运行期间，如果问题局限于 FL71 短连，可以先在 B 切回持续连接，核对控灯和真实回读。需要完整回退时按上面的 A 槽步骤恢复。

## 实施记录

| 阶段 | 证据与提交 |
| --- | --- |
| B 槽上线 | 2026-12-07 通过现场验收并进入日常运行，B 为当前与默认启动槽，间隔式短连 60 秒。验收证据见下，提交 `docs(qa): record FL71 B-slot rollout`。 |
| 官方 A 回归 | 2026-12-07 已完成实机回归与 B 槽恢复。十轮定时回读仅 1/10 成功，控制器确认 21/21 条连接释放，A 槽未达到 10/10 门槛。证据见下，记录提交 `docs(qa): record FL71 stock A release gate`。 |
| v0.3.0 发布 | 2026-12-07 因官方 A 短连回读未达标暂停。2026-12-16 在发行说明中披露已知限制后发布，建议保留默认持续连接。官方 A 短连复测与正式版 B 槽部署仍未完成。 |

### 2026-12-07 · B 槽上线验收

- **恢复点与部署。** 临时授权前创建 VMware 恢复点 `FL71-pre-B-20261207`，共享引导、A/B 和 HA 数据位于同一虚拟磁盘并纳入恢复点。完整加密 HA 备份已存至 VM 外并核验，原 HA 用户的恢复材料已实测可用。切换前官方 A 为 good，FL71 实际回读为开启、4000 K、屏幕阅读。A/B 均为 good，无待切换的 HAOS 更新。B 启动并激活，运行镜像摘要与计划一致，FL71 的 24 个文件与 `3c75d66` 逐一相符。Core 为 2026.12.0，`ha core check` 通过，TTLock 全程禁用。
- **App 接管。** App 将色温从 4000 K 调至 4800 K。HA 竞争探针在 18.002 秒超时，App 仍能调至 4660 K。强制停止 App 后保持手机蓝牙开启，HA 手动刷新在 8.136 秒内回读 4660 K（含界面耗时），HCI 确认释放。
- **显式控灯与定时回读。** 在 60 秒间隔到期前触发控灯，0.677 秒后开始实际建连，写入并回读 2900 K 后释放。随后独立采样的十轮定时回读均得到 2900 K，并由 HCI 确认实际释放。第 2 至第 10 轮从上轮 HCI 释放到下轮开始间隔为 60.003–60.006 秒。第 2 轮补连一次，其余各轮为零。十轮均无 `0x3E`，其中七轮观察到重复 MTU。

  | 定时轮次 | D-Bus 断开请求至 HCI 释放（秒） |
  | --- | ---: |
  | 1 | 2.303 |
  | 2 | 2.762 |
  | 3 | 1.989 |
  | 4 | 2.404 |
  | 5 | 1.830 |
  | 6 | 2.697 |
  | 7 | 1.876 |
  | 8 | 2.618 |
  | 9 | 2.012 |
  | 10 | 1.910 |

- **自动化。** App 将色温从 2900 K 调至 3620 K 后退出，手机蓝牙保持开启。21.026 秒后下一轮定时回读收到实际 `8103`，HA 原生轨迹于北京时间 12:29:40 执行一次，事件新旧值相符。随后一轮实际同值回读并释放，轨迹的上一条和下一条按钮均不可用，规则仅执行一次。
- **清理与日常运行。** 临时规则先禁用再移除，重新加载 HA 自动化后确认临时规则已移除、原有两条规则仍在，原夜间自动化文件逐字节保留。实际灯具恢复开启、4000 K、屏幕阅读，上下灯亮度均恢复，Android 的屏幕超时与蓝牙也已恢复。两台在用青萍设备中，一台持续有新读数，另一台切槽前在 A 已不可用，此时状态相同。核验采集副本摘要后清理宿主机暂存数据，撤销官方短时登录授权及本窗口唯一的临时 SSH 公钥，确认调试端口关闭、HA HTTP 返回 200。B 保持当前与默认启动槽，日常使用间隔式短连 60 秒。官方 A 发版回归与公开发布待执行。

### 2026-12-07 · 官方 A 回归与 B 槽恢复

- **切槽与前版对照。** 切槽前已核验 VM 外的当期 B 加密备份。A 运行官方 HAOS 18.4，核对原版 `bluetoothd` 和官方 RAUC keyring，Core 为 2026.12.0，TTLock 保持禁用。装入 `v0.2.0` 标签对应的 `714f9d4` 后成功加载。观察到的六条连接均出现重复的待应答 ATT MTU 请求，两次请求间隔 4–12 微秒。D-Bus 尝试写入 `4102`，HCI 未见实际发出的 `4102` 或收到的 `8103` 通知。
- **候选升级与持续连接。** 候选在本地 Python 3.14.10 上通过 60 项单测。原位换入 `3e3cd5a` 的全部 24 个集成文件，`ha core check` 通过。原配置条目、22 个实体 ID 与原有自动化均保留。持续连接实际回读 4000 K，HA 原生控灯后实际回读 4010 K。切到按需短连后，首次手动回读 4010 K，HCI 确认释放。
- **App 接管与显式控灯。** App 接管后依次设置 4810 K、4550 K，并行的 HA 手动刷新约 18 秒超时。App 退出且手机蓝牙保持开启后，首次手动连接及唯一补连均出现重复的待应答 ATT MTU 请求，间隔分别为 2 和 4 微秒。HCI 均未见实际 `4102` 或 `8103`，两条连接均确认释放。切到间隔式短连 60 秒后，在下一轮定时前立即发起显式控灯，首次连接和唯一补连均在握手时失败，控灯未成功。
- **60 秒定时回读。** 独立于 App 和手动操作采样十轮，相邻轮次开始间隔为 62.999–66.405 秒。仅第 3 轮完成 `4102 → C102 → 4103 → 8103` 并实际回读 4550 K，D-Bus 请求断开后 2.043 秒由 HCI 确认释放。第 1、2、4–10 轮的 HCI 均未见实际 `4102` 或 `8103`。十轮涉及的 21 条连接全部由控制器确认释放，其中 18 条出现重复的待应答 ATT MTU 请求，两条出现早期 `0x3E`。实际回读 **1/10**，未达到 **10/10** 门槛，连接释放为 **21/21**。
- **自动化。** 十轮结束后，App 将色温从 4550 K 调至 3660 K 并退出，手机蓝牙保持开启。北京时间 13:07:46 的定时回读得到 3660 K，这次变化只触发临时规则一次。13:08:49 再次实际回读同值后未出现新轨迹。随后禁用并移除临时规则，核对原自动化文件逐字节一致，HA 中仍可见原有两条规则。
- **回滚与清理。** B 恢复为当前和默认启动槽，A/B 均为 good。运行的 24 个集成文件与日常基线 `3c75d66` 相符，集成清单版本为 `0.2.0`，运行中的补丁版 `bluetoothd` 的 SHA-256 与基线一致。Core 检查通过，TTLock 仍禁用，22 条实体记录保留。间隔恢复为 60 秒，实测灯具开启、屏幕阅读模式、4000 K、上灯 100%、下灯 12%。B 定时回读收到实际 `8103`，D-Bus 请求断开后 2.444 秒由 HCI 确认释放。手机显示设置已恢复，App 已退出且蓝牙开启。采集副本经摘要核验，HA 临时数据已清理，临时宿主机 SSH 公钥和管理员授权均已撤销，调试端口拒绝连接，HA HTTP 返回 200。

### 2026-12-16 · v0.3.0 发布核验

- **适用范围。** 官方 A 上的持续连接控灯和状态回读通过，间隔式短连回读仍只有 1/10 成功。此次发布沿用上次真机结果，未在原 HA 切槽、安装新版或重测。与候选 `3e3cd5a` 相比，集成文件仅增加了刷新按钮图标。README 和发行说明已说明短连限制和切回持续连接的方法。
- **版本与校验。** `v0.3.0` 指向 `5b51f11`。按 Core 2026.12.0 的 Python 3.14.10 基线完成编译和 61 项单测。[主分支校验](https://github.com/Juicpt/ha-laifen-l1-pro/actions/runs/49616943929)与[发布工作流](https://github.com/Juicpt/ha-laifen-l1-pro/actions/runs/49617181418)均通过，包括 HACS 和 Hassfest。
- **分发。** [GitHub 正式版](https://github.com/Juicpt/ha-laifen-l1-pro/releases/tag/v0.3.0)正文与日志一致。公开 ZIP 中的 24 个集成文件逐一匹配标签提交的 Git 对象。北京时间 02:38，HACS 与 Marketplace 共用的[公开目录](https://data-v2.hacs.xyz/integration/data.json)仍列出 `v0.2.0`，客户端的新版展示尚未确认。
