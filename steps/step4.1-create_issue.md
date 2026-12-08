# Step 4.1：创建或复用 issue

开发前按当前计划项的 `agentname` 选择模板，为 torch_npu 创建或复用 issue，完成后交回 Step 4。Step 4 在 `api-adaptation` 开发完成后核实本批改了 op-plugin 时，再处理插件仓的 issue。

## 输入交付件

`RUN_DIR` 为 `AI_LOOP/data/run_data/<run-id>/`，基础信息和适配计划从批次根目录读取。Step 4 每次调用指定一个目标仓，本仓草稿、查重进度和回读记录保存在 `RUN_DIR/torchnpu/` 或 `RUN_DIR/opplugin/`。

| 前序步骤 | 字段 | 用途 |
|---|---|---|
| Step0 | `basic_information.json.problem-description` | 问题描述与任务目标 |
| Step0 | `basic_information.json.torch_npu_latest_source` | 源码仓路径，读取贡献要求 |
| Step0 | `basic_information.json.preparation_config.torch_npu_repo` | 接收 torch_npu issue 的主仓 |
| Step0 | `basic_information.json.chip_type` | 已记录的设备型号 |
| Step0 | `basic_information.json.venv` | 按 Step 4 的目录规则确定 API 适配目标及策略表 |
| Step0 | `basic_information.json.pytorch_version` | 已准备的 PyTorch 版本 |
| Step0 | `basic_information.json.torch_npu_version` | 已准备的 torch-npu 版本 |
| Step3.1 | 当前 `adapt-plan` 计划项的 `agentname`（见 `adapt-information.json`） | 选择对应任务的模板 |
| Step3.1 | 同一计划项的 `task-branches[]` | 本次处理对象 |
| 插件分支 | `basic_information.json.op_plugin_source`、`adapt-information.json.git-control.op-plugin-commit`、`api-loop/result.json` 及子代理交付材料 | 从插件仓的 `upstream` 确定接收仓，对照插件开发基线和逐 API 结果确定本张 issue 的范围 |
| 本步续跑 | `issue.json.repository` | 已有 issue 所在仓库 |
| 本步续跑 | `issue.json.number` | 已有 issue 编号 |

### `api-adaptation` 的策略输入

将 `task-branches[]` 每项去掉 `adapt-` 前缀，按 [Step 4 的 venv 对照表](step4-subagent_development.md) 在 `AI_LOOP/data/api-support.sqlite3` 选择本次表。固定版本只读对应版本表。目标表或 API 缺失时交回具体缺项。

| 字段 | 用途 |
|---|---|
| `API名称`、`API真正名字` | 在所选表匹配 API，别名定位到同表正名 |
| 正名行的 `适配策略` | 确定本次任务目标和验证计划 |

## 1. 按 agentname 选择模板并保存草稿

1. 按 `agentname` 选择对应的 issue 模板。
   - **`api-adaptation`** 的 torch_npu issue 使用 [templates/issue-template.md](../templates/issue-template.md)。标题写明 PyTorch nightly 或固定版本的主次版本号，正文按本批 API、适配策略和验收目标填写。“补充testcase”任务写清要验证哪些 API 及其行为，支持结论留给实测。开发后若需为本批插件改动另建或复用 issue，按下方的插件分支选模。
   - **其他 agent** 沿用该任务已配置的专属模板。未配置或对应文件不存在时，使用同一份[默认模板](../templates/issue-template.md)。默认模板缺失时交回缺失路径。
2. 按模板填写标题和正文，在本次目标仓的材料目录中以 UTF-8 保存为 `issue-title.txt`、`issue-body.md`。
3. 核对标题为非空单行、任务范围与输入一致，清除占位符和填写提示。

### `api-adaptation` 的 op-plugin 分支

Step 4 核对本批确有 op-plugin 改动后，按插件仓要解决的问题选择表单，只写实际涉及插件改动的 API。仅依赖已有插件 PR 时，在本批发布材料中关联该 PR 即可。

| 插件问题 | 表单 | 正文重点 |
|---|---|---|
| 新增算子或补齐缺失能力 | [功能需求](../templates/500-feature-request.yml) | 使用场景、当前缺口、预期能力、设计与测试方案 |
| 修复已有实现的错误行为 | [Bug 反馈](../templates/400-bug-report.yml) | 环境、复现步骤、实际与预期结果，有报错时附完整堆栈 |
| 性能回退或吞吐不足 | [性能问题](../templates/410-performance.yml) | 运行环境、衡量指标、测量条件和已有对比结果 |

沿用 YAML 的标题前缀、栏目和必填项，将填写后的内容保存为插件仓的 Markdown 草稿。例如，同批给 A、B 补测，只有 B 涉及插件修复。torch_npu 的 issue 用原有 Markdown 模板跟踪 A、B，插件 issue 用 Bug 表单记录 B 的复现与验证结果。

用户只要草稿时，交付本仓的标题和正文并结束。材料不足时，交回草稿及缺项。要求发布且核对通过时，继续下节。

## 2. 查重并发布

从 AI_LOOP 根目录执行。将 `RUN_DIR` 设为 Step 4 传入的批次根目录。torch_npu 的命令传 `--run-dir "$RUN_DIR/torchnpu"`，op-plugin 传 `--run-dir "$RUN_DIR/opplugin"`。该参数同时指定目标仓和本次读写的材料目录。

脚本从所传目录的上一级读取共享的 `basic_information.json`。在所传目录内读取 `issue-title.txt`、`issue-body.md`，并在同一目录维护 `issue-search.json`、`issue-publish-state.json` 和最终的 `issue.json`。`issue.json.run-id` 取上一级批次目录名。

### torch_npu

使用 `basic_information.json` 中的 `preparation_config.torch_npu_repo` 确定接收 issue 的主仓。下表中的 `QUERY` 是为这张 torch_npu issue 选定的关键词，`ISSUE_URL` 是交接的本仓 issue 链接，`NUMBER` 是查重后确认匹配的本仓编号。

| 操作 | 完整命令 |
|---|---|
| 续跑时按已有记录查询 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/torchnpu"` |
| 按交接的 issue 链接查询 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/torchnpu" --issue-url "$ISSUE_URL"` |
| 按关键词查重 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/torchnpu" --keyword "$QUERY"` |
| 确认是同一问题，复用候选编号 | `python3 -B scripts/publish_issue.py reuse --run-dir "$RUN_DIR/torchnpu" --number "$NUMBER"` |
| 查重确认无匹配，创建 issue | `python3 -B scripts/publish_issue.py create --run-dir "$RUN_DIR/torchnpu"` |

### op-plugin

根据 `basic_information.json.op_plugin_source` 定位插件源码仓，相对路径从 AI_LOOP 根目录解析。使用该源码仓的 `upstream` 确定接收 issue 的主仓。下表中的 `QUERY` 针对本次插件改动，`ISSUE_URL` 和 `NUMBER` 均取插件仓自己的 issue。

| 操作 | 完整命令 |
|---|---|
| 续跑时按已有记录查询 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/opplugin"` |
| 按交接的 issue 链接查询 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/opplugin" --issue-url "$ISSUE_URL"` |
| 按关键词查重 | `python3 -B scripts/publish_issue.py search --run-dir "$RUN_DIR/opplugin" --keyword "$QUERY"` |
| 确认是同一问题，复用候选编号 | `python3 -B scripts/publish_issue.py reuse --run-dir "$RUN_DIR/opplugin" --number "$NUMBER"` |
| 查重确认无匹配，创建 issue | `python3 -B scripts/publish_issue.py create --run-dir "$RUN_DIR/opplugin"` |

### 查重与复用规则

1. 新任务先按关键词查重，搜索本仓开放和已关闭的 issue，多个查询词可重复传 `--keyword`。已有链接时按链接查询，核对链接属于本次目标仓。续跑使用上次相同的仓库子目录，按记录中的 `repository` 和 `number` 回读。子目录缺少记录时，旧批次根目录中仓库匹配的记录可用于定位，同仓编号冲突时先核查。
2. API 适配用完整 API 名称搜索，逐条核对目标 PyTorch 版本。nightly 和固定版本分别跟踪，固定版本按主次版本查重，例如 `2.14.0+cpu` 对应 PyTorch 2.14。旧 issue 未注明版本时先核对关联材料。
3. 目标仓、问题、处理对象和验收目标一致，且 API 适配目标版本吻合时，复用对应编号。确认本仓没有匹配的 issue 后再创建。

查询返回 `status=searched`、`issues[]`。每条含 `number`、`title`、`body`、`state`、`html_url`。查询词和搜索结果可分次累积，判断由 AI 完成。仅在已获授权用草稿替换已有正文时，给 `reuse` 加 `--update-body`。

`issue-publish-state.json` 由发布脚本自动维护。创建请求发出前写入 `creating`，取得编号后补记编号，回读确认后写入 `confirmed` 并生成交付用的 `issue.json`。首次查重只生成 `issue-search.json`，agent 无需预建状态文件。

发布返回 `searched` 时重新比对。返回 `pending` 时用同一仓库子目录回查。已有编号就按链接查，无编号就按关键词查，找到匹配记录后用 `reuse` 确认。返回 `error` 时按错误处理。查询失败或仍无法判断是否同一问题时，保留草稿和候选编号。

## 输出交付件

创建、复用或更新后回读远端，保存最终正文到本仓 `issue.json.body`。将 `torchnpu/issue.json` 或 `opplugin/issue.json` 的路径及 `issue.json.url` 交回 Step 4，供对应仓库的 PR 关联。独立调用时交回调用方。

| 文件或字段 | 内容 |
|---|---|
| `issue-title.txt` | 单行 issue 标题 |
| `issue-body.md` | UTF-8 的 issue 草稿 |
| `issue.json.status` | 本次创建或复用的结果 |
| `issue.json.repository` | 接收 issue 的主仓 |
| `issue.json.number` | 回读确认的 issue 编号 |
| `issue.json.url` | 回读确认的 issue 链接 |
| `issue.json.title` | 远端标题 |
| `issue.json.body` | 远端最终正文，供 Step4.2 使用 |
| `issue.json.run-id` | 本次运行目录名 |
