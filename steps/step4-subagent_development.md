# Step 4：适配开发

## 输入

接收AI_LOOP根目录和本次`data/run_data/<run-id>/`目录的位置。进入本步时，环境和开发分支已准备好，Step 3.1已将`adapt-plan`写入本次`adapt-information.json`。

本次运行目录提供`basic_information.json`、`requirements.txt`、`adapt-information.json`及已有问题、PR、CI等材料。主agent按以下三步完成本批任务。

## 第一步：创建或复用 torch_npu 的 issue

调用子代理前，主控按 [Step 4.1](step4.1-create_issue.md) 在 torch_npu 主仓创建或复用本批 issue，写清本批 API、问题和验收目标，将链接保存到本次运行目录。向 Step 4.1 提供运行目录、问题描述、问题分析及补充证据的实际路径。材料可合并为一份报告，也可分开提供。核心材料缺失时先补齐，再启动开发。

## 第二步：编排并调用subagent

### 1. 编排调用顺序

读取本次`adapt-information.json`的`adapt-plan`，按[Step 3.1的编号规则](step3.1-dispatcher.md)整理执行顺序：先执行第一组，再执行第二组，依次推进；同组可乱序，当前所有subagent仍逐个串行调用。

每项按`agentname`选择subagent，执行范围为该项的`task-branches`。当前串行调用subagent，使用前台调用，等待其返回后再验收结果并继续下一项；失败或未完成时先处理当前项。

### 2. 准备通用交接内容

本节交接表即为主控调用依据，无需预读下游技能文档。下游的输入解释、策略选择和内部规则由对应子代理自行读取处理。

每次调用都交付当前计划项，并明确以下信息的来源。交接前确认来源可访问，由subagent从来源读取实际内容，不另存一份环境、源码或分支配置。

| 通用信息 | 提供的地址或读取位置 |
|---|---|
| 路径基准 | AI_LOOP根目录的绝对路径；基础信息中的相对路径均以此解析 |
| 本次运行目录 | 完整run-id目录的绝对路径；其中全部文件和子目录均可按需读取，后续新增材料自动纳入 |
| 本次任务与问题 | 当前计划项；`basic_information.json`的`problem-description`及运行目录中的issue、PR、CI等材料 |
| 已安装环境 | `basic_information.json`的`python`、`venv`、`activate`及环境准备状态；`requirements.txt`为本次依赖清单 |
| 源码位置 | `basic_information.json` 的 `pytorch_source`、`torch_npu_latest_source` 和 `op_plugin_source` 分别指向 PyTorch、torch_npu 和 op-plugin。`op_plugin_commit` 是本批 wheel 对应的插件提交 |
| 实际开发分支 | torch_npu 和 op-plugin 使用 `adapt-information.json` 中的同一个 `development-branch` 名称。`git-control.head-commit` 和 `git-control.op-plugin.head-commit` 分别记录最近一次 Step 3 就绪时的提交。核对本批插件改动时，从首次就绪时记录的 `git-control.op-plugin-commit` 开始比较 |

### 3. 按subagent类型准备专属交接内容

#### api-adaptation

| 专属信息 | 提供的来源与约定 |
|---|---|
| 待处理API | 当前计划项的`task-branches`，去掉`adapt-`前缀得到API名称，保持本项原顺序和范围 |
| API策略表 | 交接 `data/api-support.sqlite3` 的绝对路径及本次表名，按下表从 `basic_information.json.venv` 选取。按 `API名称` 匹配，在同表通过 `API真正名字` 定位正名并读取 `适配策略`、`API适配分类`；本批分类反馈也归该表 |
| API文档 | 本次 `adapt-information.json.api-docs`，按正名API取得HTML；映射路径相对本次run目录。将对应文档路径随API清单交给 `api-adaptation` |
| 结果位置 | 本次run-id目录为任务结果目录，逐API结果保存为`api-loop/result.json`；测试文件写入本次torch_npu源码仓 |
| 逐API状态 | subagent把进度写到本次`adapt-information.json`的`api-status`；测试通过为`支持`，需要继续适配为`待适配`，尚未完成的补测保持`补充testcase` |

沿用 [Step 2.1 的选表规则](step2.1-api_prepare.md)。下表路径均相对 AI_LOOP 根目录，绝对路径按同一目录结构识别。

| Step 0 的 venv | 适配目标 | 交接表名 |
|---|---|---|
| `data/venv/python-<Python版本>` | PyTorch nightly | `API支持数据` |
| `data/venv/torch-<torch版本>/python-<Python版本>` | 目录中 torch 的主次版本 | `API支持数据_<主版本>.<次版本>` |

固定版本即使用了 nightly 的 torch-npu wheel，也沿用固定版本表。路径无法识别或目标表缺失时，向调用方报告缺项。若已安装的 `api-adaptation` 只支持主表，固定版本任务停在调用前，报告待支持的表名，以免分类反馈写入主表。

派发时指明当前 `adapt-plan` 的计划项键（如 `step1`），由子代理直接读取该项的 `task-branches`。主控核对派发范围与原项逐名、逐序一致。Step 2.1 已按数据库正名合并的任务沿用计划结果。计划中仍列出的不同入口逐名下发，主控和子代理不得再按对象归并。

### 4. 调用子代理并接收结果

子代理定位到需要修改 op-plugin 的 API 时，直接在本批插件开发分支上实施并验证。每个计划项完成后，子代理按 API 交回实际改动的仓库、文件及验证结果。未完成的计划项由主控继续跟进。

## 第三步：核对本批改动并准备 PR

按计划项的 `agentname` 收集对应子技能交回的发布材料。

### api-adaptation

使用 api-adaptation 交回的交付清单、改动说明及验证报告，结果入口为本次运行目录的 `api-loop/result.json`。测试或辅助文件在验证后有改动时，交给原子代理重新验证。

子代理建议撤回某项 API 时，主控核对 api-adaptation 在 Step 3 所做的实现改动、实际加载的构建和失败日志，再看换条实现路径会怎样。报告只解释了当前接口为什么失败时，把失败用例交回子代理，由子代理选择修改哪一层实现，并用原用例验证。复测通过后，由子代理按 api-adaptation 的代码复核流程登记支持状态。只有源码或实测能说明原用法必需的能力在目标设备上无法实现时，才用该报告执行撤回。

### 有插件改动时调用 Step 4.1 创建或复用 op-plugin 的 issue

本批子代理开发完成后，主控以 `git-control.op-plugin-commit` 为起点，在 op-plugin 仓核对本批最终保留的改动，并与逐 API 交付结果对照。确认本批有插件改动时，调用 [Step 4.1](step4.1-create_issue.md)，指定目标仓为 op-plugin，传入本次运行目录、本仓要解决的问题、涉及的 API、实际改动和验证结果。由 Step 4.1 根据问题选择模板，创建或复用 issue。

本批没有插件改动时，跳过插件 issue、PR 和分支推送。如果本批依赖之前的插件 PR，在本批发布材料中关联已有 PR。

共享映射继续指向本批开发分支。只发布 torch_npu 时，由 [Step 4.2](step4.2-create_pr.md) 在发布成功后清理本批未使用的插件分支。

### 创建或更新 PR

各计划项的材料齐备后，主控对照实际改动核实 `api-adaptation` 交回的 `publish-repositories`，逐仓调用 [Step 4.2](step4.2-create_pr.md)，每次交付本次运行目录、本批需要发 PR 的所有仓库名、当前目标仓、本仓的开发分支、涉及的 API 及对应验证材料。torch_npu PR 关联本次运行目录下 `torchnpu/issue.json` 中的 issue，op-plugin PR 关联 `opplugin/issue.json` 中的 issue。各仓的 PR 草稿和发布记录保存在各自的 issue 所在目录。清单中的 PR 均已回读，如果有双 PR ，他们的正文已相互引用后，结束本批发布。
