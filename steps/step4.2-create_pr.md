# Step 4.2：为一个 issue 创建或更新 PR

沿用 Step4.1 的 issue，同一 issue 已有对应 PR 时续用原 PR。

## 输入交付件

`RUN_DIR` 为 `AI_LOOP/data/run_data/<run-id>/`。`basic_information.json` 和 `adapt-information.json` 位于其根目录。Step 4.2 按下表读取本次交付的 issue、任务、源码和已审阅提交等输入。`issue.json` 按 Step 4 指定的目标仓读取，torch_npu 用 `RUN_DIR/torchnpu/issue.json`，op-plugin 用 `RUN_DIR/opplugin/issue.json`。

| 字段 | 用途 |
|---|---|
| `issue.json.repository` | 关联 issue 所在主仓 |
| `issue.json.number` | 关联 issue 编号 |
| `issue.json.url` | PR 关联的 issue 链接 |
| `issue.json.body` | 问题描述与验收目标 |
| `basic_information.json.venv` | 按 [Step 4 的目录规则](step4-subagent_development.md) 确定本批 API 的适配目标，与关联 issue 核对 |
| `basic_information.json.torch_npu_latest_source` | torch_npu 源码仓路径，相对 AI_LOOP 根目录 |
| `basic_information.json.op_plugin_source` | op-plugin 源码仓路径，相对 AI_LOOP 根目录 |
| `adapt-information.json.adapt-plan.step1.agentname` | 选择 torch_npu PR 的填写模板 |
| `adapt-information.json.development-branch` | 本次开发分支 |
| `adapt-information.json.task-branches[]` | 本分支负责的任务范围 |
| `adapt-information.json.api-status` | 发布时的适配进展 |
| `adapt-information.json.git-control.op-plugin-commit` | Step 4 核对本批插件改动的起点 |
| `adapt-information.json.publish-repositories[]` | `api-adaptation` 交付的待发布仓库名，取值为 `torchnpu`、`opplugin` |
| `REVIEWED_SHA` | 本次目标仓已审阅并用于发布的 40 位提交 SHA |

旧 `issue.json` 缺少 `body` 时，按仓库和编号回读远端补齐。PR 的改动说明对照 `REVIEWED_SHA` 的实际提交差异。

### `api-adaptation` 的验证输入

从 `api-loop/result.json` 的每条 `results[]` 读取下列字段，报告路径相对 `RUN_DIR`。

| 字段（相对 `results[]`） | 用途 |
|---|---|
| `api` | 被验证的 API |
| `database_api`、`classification_source.table` | 定位本批 API 正名及策略表；nightly PR 据此填写分类表 |
| `test_files[]` | 测试文件，相对 torch_npu 源码仓 |
| `execution` | NPU 验证进展 |
| `report` | NPU 报告及其关联的 JUnit |
| `device_validation.npu.log` | NPU 原始日志（如有） |
| `device_validation.cuda.execution` | GPU 验证进展 |
| `device_validation.cuda.report` | GPU 报告及该次运行的环境、JUnit、审计和日志 |
| `device_validation.cuda.reason` | GPU 验证受阻原因（如有） |
| `notes` | 失败或未完成项的说明 |

发布脚本会核对本批 `task-branches` 和逐 API 结果。脚本报缺项或状态不一致时，将对应计划项和报错交回原子代理处理。

## 1. 确定发布哪个提交

本批编译过 wheel 时，复测通过后、暂存前，从 AI_LOOP 根目录运行 `python scripts/op_plugin_build_diff.py --run-dir "$RUN_DIR"`，只发布 torch_npu 时也执行。脚本从 `basic_information.json` 的 `last-torchnpu-wheel-sources.opplugin.source_diff.path` 找到相对本次 run 的 `source.patch`，以 Step 3 的 `git-control.op-plugin-commit` 核对本批源码。它按编译前后的差异清理生成文件和生成内容，保留同文件内的适配改动。构建后又修改过的冲突文件会被保留，按提示核对后再继续。清理成功会输出这次 `source.patch` 的路径，按其内容暂存插件改动，用 `git diff --cached` 核对后提交。发布任一仓前，脚本逐项核对本批实现适配 API 的 NPU 通过记录，确认各自的快照对应同一个最终 wheel 和插件补丁。缺少哪项就交回子代理用最终 wheel 补测哪项；双仓批次在首次推送 torch_npu 前也做这项检查。

每个 PR 相对目标分支保留一个普通提交。在本批开发分支上操作：

- **首次发布**：把已验收的改动一起提交。已有一个符合范围的提交就直接沿用。
- **更新原 PR**：修改前核对 fork 和原分支，把远端完整 SHA 记为 `EXPECTED_HEAD`。在此基础上暂存代码改动，用 `git commit --amend --no-edit` 更新原提交。仅改正文或验证说明且原 PR 已是单提交时，沿用原 SHA。

**已有多个提交时**，先确认目标分支正确、预期文件均已提交且工作区干净，再整理：

1. 抓取目标分支到 `FETCH_HEAD`，用 `git rev-parse HEAD` 记下整理前的 `OLD_HEAD`。
2. 用 `git merge-base --all FETCH_HEAD "$OLD_HEAD"` 查共同祖先。仅当结果唯一时，将它记为 `PARENT`，运行 `git reset --soft "$PARENT"`，再用 `git commit -m "<本 PR 的改动摘要>"` 生成一个提交。
3. 用 `git diff --exit-code "$OLD_HEAD" HEAD --` 确认整理前后的文件内容一致。

整理完成后，审阅相对目标分支的最终差异，用 `git rev-parse HEAD` 记下本次要发布的 `REVIEWED_SHA`。

## 2. 核对哪些验证结果可以沿用

1. **对文件。** torch_npu PR 按 `REVIEWED_SHA` 核对测试和辅助文件的 SHA256。插件 PR 用本仓 `REVIEWED_SHA` 核对插件改动，用本批 torch_npu 分支的对应提交核对测试和辅助文件。推送前，`publish_pr.py` 自动核对 GPU 原始报告中的测试文件哈希，以及已登记辅助文件的 manifest 哈希。
2. **对设备和范围。** 主控核对每份报告的设备型号、实际 PyTorch 构建、执行范围及影响结果的依赖或实现；NPU 还要核对 torch-npu 构建。文件和运行条件都匹配，才沿用该设备的结果。仅删除文件时，从原始记录汇总保留用例，并注明原 JUnit 和退出码对应的运行范围。
3. **记结果和缺口。** 按设备写明已验证和待验证数量。实测失败照实记失败；还在排队的列为待复测，设备不可访问的注明受阻原因。允许部分覆盖发布时，在 GPU 行的结果栏标明“待验证”及具体范围。

GPU 验证缺少匹配证据时，主控在本批记录待复测的文件，交给原任务的验证流程处理。工作站转发时，看当前测试文件对应的 `step1-request.json`。如果 `status` 是 `needs_workstation`（等转发）或 `running`（等结果），在 PR 的 GPU 栏写明哪些用例待验证，其他发布检查通过就先发 PR。如果 `status` 变为 `result_received`，核对报告与原 PR 当前提交中的测试文件，再更新原 PR 的 GPU 栏。

PR 正文和验证统计按子代理交回的交付清单填写。

## 3. 选择模板并保存草稿

torch_npu PR 按本批计划项的 `agentname` 选择填写模板，关联 `RUN_DIR/torchnpu/issue.json` 中的 issue。op-plugin PR 按下文「op-plugin」一节填写。两个仓库分别沿用各自目标分支 `.gitcode/PULL_REQUEST_TEMPLATE.md` 的栏目、顺序和 CheckList。目标分支缺少模板时，使用[通用 PR 模板](../templates/pr-template.md)的栏目。

### API适配

API 适配 PR 在“问题与目标”中写明 PyTorch nightly 或固定版本的主次版本号。若关联 issue 的适配目标不同，先回 Step 4.1 核对。

读取本次 `basic_information.json.venv`，按下表选择 API 适配模板。即使使用通用栏目，API 内容仍按对应版本填写。

| Step 0 的 venv（相对 AI_LOOP 根目录） | API 适配 PR 填写模板 |
|---|---|
| `data/venv/python-<Python版本>/` | [nightly 模板](../templates/api-adaptation-pr-template.md)，说明本次 nightly 构建验证了哪些 API |
| `data/venv/torch-<torch版本>/python-<Python版本>/` | [固定版本模板](../templates/api-adaptation-fixed-pr-template.md)，写明目标主次版本、该版本专属 issue 和验证结论。[填写示例：PyTorch 2.15 flex_attention](../examples/pr-flex-attention-2.15.md) |

绝对路径按同一目录结构识别。固定版本环境即使安装了 nightly 的 torch-npu，也使用固定版本模板。

仅 nightly API 适配 PR 在【修改方案】中填写分类表。按本 PR 负责的 API 正名，从 `data/api-support.sqlite3` 的 `API支持数据` 表读取 `分类 → 细分模块 → 细分场景` 和单独的 `API适配分类`。固定版本 PR 按固定版本模板说明改动和测试覆盖，无需填写分类表。

- 当前 PR 最终保留的每个 API 正名写一行。「分类原因」按库内的 `分类待审核` 填写：为「否」时按 nightly 模板留空；为「是」时从 `data/api-classification/classification-evidence.jsonl` 取 `category_reason`、`module_reason`、`scenario_reason`，在同一格按分类、模块、场景各写一句。缺哪层依据就注明哪层待补。
- 若使用候选标签，在表后列出候选名称、父级、职责和适用边界，说明现有定义为何无法覆盖，并引用候选定义记录中的审核状态。同一候选列一次。详见[分类审核规则](../references/api-classification/rules.md)。

### op-plugin

按 op-plugin 目标分支的 PR 模板起草。在【合入来源】填写 `RUN_DIR/opplugin/issue.json` 中的完整 issue 链接。在【修改方案】对照插件仓本次审阅的差异，写明改了哪个算子或实现、解决了什么问题、涉及哪些 API。按模板说明资料和接口变更，核对 CheckList。

在【功能验证】填写这些改动对应的测试场景、方法和实测结果，引用子代理交回的用例和验证材料。例如，只有 API B 改了插件，插件 PR 就写 B 的改动及验证结果。用例在 torch_npu 仓时，注明用例所在仓库及路径。

### 通用填写与保存

正文中的开发做法、测试验证及评审回复写法，见[PR 正文和评论怎么写](../references/pr-writing.md)。

1. 从目标分支 PR 模板（含 CheckList）及 `CONTRIBUTING.md` 查标题要求；没有规定时写清改动对象和内容。
2. 所选模板含【功能验证】表格时，使用原列名和顺序逐列填写。默认 NPU、GPU 各一行，硬件型号不同时增行，同型号仅保留最终结果。部分覆盖时列明已验证和待验证的数量，失败、错误和跳过按实填写。后续结果更新对应设备行。历史轮次和详细日志留在批次记录，评审需要时在相关评论中引用。
3. 首次发布按模板起草。更新原 PR 时先读取线上最新正文，按当前模板整理本次涉及的段落。在本仓的材料目录用 UTF-8 保存 `pr-title.txt` 和 `pr-body.md`（torch_npu 用 `RUN_DIR/torchnpu/`，op-plugin 用 `RUN_DIR/opplugin/`）。核对本仓提交和关联的 issue，清除占位符、填写提示、内部单据、服务器绝对路径和认证信息。

```bash
python3 -B scripts/render_gpu_result.py "$RECEIPT" --draft "$RUN_DIR/torchnpu/pr-body.md" \
  --plan "$DEVICE_PLAN" --source "$SOURCE_REPO" --commit "$REVIEWED_SHA"
```

上例用于 torch_npu 固定版本和 nightly API 适配草稿，每次更新一个 GPU 或 NPU 型号的验证行。

- **全量测试**：按当前提交在该型号上的完整用例清单填结果。
- **局部补测**：JUnit 和退出码填本轮。重跑文件取本轮结果，其余文件用 `--reuse` 沿用已核实的同型号记录，缺少证据的用例计为待验证。

按当前结果重写表下对应设备的说明。回执字段、历史日志和 `--reuse` 示例见[设备验证回执](../references/device-verification-receipts.md)。

用户只要草稿时，交付标题、正文和待补信息并结束；要求发布且开发、必要验证和审阅已完成时，继续下节。[已填写示例](../examples/pr-module-call.md)

## 4. 发布并回读

首次发布、补测和 Step 5 更新都按以下顺序处理。从本批 `adapt-information.json` 的 `publish-repositories` 读取待发布仓库名。AI_LOOP 按仓库名定位源码仓，从该仓的 `origin` 取得推送地址，从 `upstream` 取得 PR 的目标仓。每次处理一个仓，续跑时沿用本批记录。下文的 `PR_DIR` 是该仓在本批的材料目录，`RUN_DIR` 仍指本批运行目录。

| Step 4 指定的仓库 | `PR_DIR` | 本 PR 关联的 issue |
|---|---|---|
| torch_npu | `RUN_DIR/torchnpu/` | `torchnpu/issue.json` 中的 issue |
| op-plugin | `RUN_DIR/opplugin/` | `opplugin/issue.json` 中的 issue |

双 PR 批次首次发布时先发 torch_npu。回读取得 `torchnpu/pr.json` 的 `url` 后，在 op-plugin 草稿的【合入来源】保留本仓 issue，另写一行「配套 torch_npu PR」并附该完整 URL，再发布 op-plugin。

从 AI_LOOP 根目录执行。两个 SHA 分别取各仓整理后实际审阅的提交。按本批的 `publish-repositories` 选择下面对应的命令：

```bash
python3 -B scripts/publish_pr.py --run-dir "$RUN_DIR/torchnpu" --commit "$TORCH_NPU_REVIEWED_SHA"
```

```bash
python3 -B scripts/publish_pr.py --run-dir "$RUN_DIR/opplugin" --commit "$OP_PLUGIN_REVIEWED_SHA" --api "$PLUGIN_API"
```

`PLUGIN_API` 填实际涉及插件改动的 API 全名。一批有 A、B 两项且仅 B 改插件时，只传 B。多项改插件时逐项追加 `--api`。若在目标分支上重新整理了插件提交，且继承的改动与本批改到了同一文件，在插件命令末尾加 `--work-commit "$OLD_HEAD"`，传第 1 节记录的整理前插件开发提交。更新已有 PR 并推送新提交时，在对应仓命令末尾加 `--expected-head "$EXPECTED_HEAD"`，传修改前回读的该 PR 远端 SHA。

1. **核对本仓的发布范围。** 在本仓核对 `origin` 的 fork、开发分支、`upstream` 的目标分支和本仓的 `REVIEWED_SHA`。确认相对目标分支只有一个普通提交，审阅完整差异。发布 op-plugin 时，将这份差异与 Step 4 从 `git-control.op-plugin-commit` 起核实的本批插件改动逐项对照。若夹带其他任务的改动，回到第 1 节整理并重新审阅。本批没有插件改动时，跳过插件推送和 PR。读取 `PR_DIR` 中的标题和正文，核对正文关联了本目录 `issue.json` 中的完整链接，且 issue 属于本仓。格式有误时先修正草稿。
2. **查找原 PR。** 首次发布和续跑都先查询远端。若 `PR_DIR/pr.json` 已有回读记录，按其中的仓库和编号查原 PR。上次发布中断时，查看同目录的 `publish-state.json`，用已取得的编号查询。尚无编号时，按目标仓、目标分支、来源 fork 和开发分支查找，再核对关联的本仓 issue。已有唯一匹配就沿用。记录冲突或远端结果不确定时先核实，避免因两个仓分支同名或请求超时而重复创建。
3. **推送本仓提交，再创建或更新 PR。** 将本仓已审阅的提交推送到本仓 `origin` 的开发分支。更新原 PR 时，仅在远端仍指向第 1 节记录的 `EXPECTED_HEAD` 时覆盖。远端已是 `REVIEWED_SHA` 时直接继续，远端有其他新提交时重新整合、验证和审阅。核实远端分支指向 `REVIEWED_SHA` 后，用本仓草稿更新匹配的 PR。首次发布且确认没有原 PR 时，先在 `PR_DIR/publish-state.json` 记下即将发起创建，再提交请求，收到 PR 编号后写回同一文件。中断、超时或返回 409 时，从本仓的第 2 项恢复。上次创建结果尚未确认时，保留恢复记录，继续查询原 PR。
4. **回读并保存。** 从目标仓回读 PR，核对 GitCode 上实际关联的 issue、远端提交、标题、正文和文件清单。若平台尚未建立关联，关联本仓 issue 后再次回读。文件清单须与第 1 项审阅的本仓差异一致。全部吻合后，将回读结果写入 `PR_DIR/pr.json`，再在 `data/pr-tracking.json` 按本 PR 链接登记或更新一项，保留 `pr_url`、相对 AI_LOOP 根目录的 `run_data` 和远端状态 `pr_status`。同一批有两个 PR 时，两个链接分别登记，`run_data` 指向同一批次。若一个仓已完成、另一个仓中断，续跑从中断仓的材料目录恢复。
5. **补齐双 PR 正文互引。** 取得 `opplugin/pr.json` 的 `url` 后，读取 torch_npu PR 的线上最新正文，在【合入来源】的本仓 issue 链接下补上「配套 op-plugin PR」及完整 URL，只更新正文。回读两张 PR，确认各自引用本仓 issue 和对方 PR，将回读的正文同步到各自的 `pr-body.md`。互引中断后执行 `python3 -B scripts/publish_pr.py --sync-pr-links "$RUN_DIR"`，用两份 `pr.json` 定位原 PR，只补缺失的链接，保留线上已有编辑。两边互引均已回读即完成双 PR 发布。

每张 PR 首次发布或推送新提交后，回读确认远端 `head_sha`，立即按 [Step 5 第五步](step5-pr_tracking&branch_management.md#第五步-触发-ai-检视并跟进合入)在该 PR 发送顶层评论 `compile`，并在本仓 `review-handling.json` 登记。一次修复如果要推送到两个仓，就分别对各自的新提交触发。仅修改正文、验证表或配套链接且提交未变时，沿用该提交的编译记录。

假设 A 是上一批的 op-plugin 分支，B 是 Step 3 为本批创建的 op-plugin 本地分支。本批只发 torch_npu PR 时，发布成功后，`publish_pr.py` 会检查 B。

- **B 直接继承 A，本批没改插件，就删 B。** Step 3 从 A 开出 B。到发布时，A 和 B 仍指向同一个提交，插件目录也没有未提交的改动。脚本记下提交号后删除本地分支 B。这个提交仍在 A 上，下批仍能通过共享映射和本批记录找到它。
- **只有 B 留着 Step 3 的合并结果，就保留 B。** 例如 A 和插件的 `master` 各有新提交，Step 3 在 B 上把两边合起来，生成了一个新的合并提交。A 和 `master` 各自保留原来的提交，其他分支或标签也没有这次合并的结果。即使本批后来没改插件，脚本也会保留 B。

如果本批开发时在 B 上又提交了插件改动，或插件目录里还有未提交的改动，脚本也会保留 B。

首次发布回读成功后，按 [Step 5 第五步](step5-pr_tracking&branch_management.md#第五步-触发-ai-检视并跟进合入)在该 PR 底部触发 AI 检视。评审修复轮由 Step 5 在逐串答复后统一发送。

本批需要发布的 PR 均已回读后，对照最终验证报告核对交接给 Step 5 的 `basic_information.json` 中的解释器、venv、torch 和 torch-npu 构建（含 `last-torchnpu-wheel`）、源码提交及设备。若有差异，把实际环境、依赖或安装包来源和报告路径记入本批 `step4-environment.json`。

## 输出交付件

下表中的文件均位于本仓的 `PR_DIR`。两个 PR 都发布时，分别向用户交付 `RUN_DIR/torchnpu/pr.json` 和 `RUN_DIR/opplugin/pr.json` 中回读的链接。本批未发布插件 PR 时，无需生成插件发布记录。

| 文件或字段 | 内容 |
|---|---|
| `pr-title.txt` | 单行 PR 标题 |
| `pr-body.md` | UTF-8 的 PR 正文 |
| `publish-state.json` | 本仓发布中断后的恢复记录，含已取得的 PR 编号 |
| `pr.json.status` | PR 发布结果 |
| `pr.json.number` | 回读确认的 PR 编号 |
| `pr.json.url` | 交回用户的 PR 链接 |
| `pr.json.repository` | 接收 PR 的仓库 |
| `pr.json.base` | 本 PR 实际使用的目标分支 |
| `pr.json.fork` | 提供改动的 fork |
| `pr.json.head` | fork 的来源分支 |
| `pr.json.commit` | 本仓已审阅并用于发布的提交 SHA |
| `pr.json.remote-sha` | 从本仓远端来源分支核实的 SHA |
| `pr.json.issue-url` | 本目录 `issue.json` 中已核实关联的 issue 链接 |
| `pr.json.run-id` | 本次运行目录名 |
| `pr.json.verification` | 相对 `RUN_DIR` 的验证交付件路径，默认 `api-loop/result.json` |
| `pr.json.api-status` | 本 PR 涉及的 API 及其发布时的适配进展 |
