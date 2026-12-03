# Step 4：适配开发

## 输入

接收AI_LOOP根目录和本次`data/run_data/<run-id>/`目录的位置。进入本步时，环境和开发分支已准备好，Step 3.1已将`adapt-plan`写入本次`adapt-information.json`。

本次运行目录提供`basic_information.json`、`requirements.txt`、`adapt-information.json`及已有问题、PR、CI等材料。主agent按以下三步完成本批任务。

## 第一步：提交issue

执行[Step 4.1：提交issue](step4.1-create_issue.md)，传入问题描述、问题分析及补充证据的实际文件路径，并提供本次运行目录和目标仓。材料可以合并为一份报告，也可以是多份文件，不固定文件名。主agent先按适用的issue模板整理正文，核对材料和缺项后再创建或复用issue，将链接保存到本次运行目录；核心材料缺失时返回补充，不启动开发。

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
| 两份源码 | `basic_information.json`的`pytorch_source`、`torch_npu_latest_source`，以及同文件中的版本和提交信息 |
| 实际开发分支 | `adapt-information.json`的`development-branch`；整批沿用该分支 |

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

由子代理报告当前计划项是否完成。未完成时，主控继续跟进该计划项；完成后接收子代理的交付结果。

## 第三步：生成 PR

按计划项的 `agentname` 收集对应子技能交回的发布材料。

### api-adaptation

使用 api-adaptation 交回的交付清单、改动说明及验证报告，结果入口为本次运行目录的 `api-loop/result.json`。测试或辅助文件在验证后有改动时，交给原子代理重新验证。

子代理建议撤回某项 API 时，主控核对 Step 3 的实现改动、实际加载的构建和失败日志，再看换条实现路径会怎样。报告只解释了当前接口为什么失败时，把失败用例交回子代理，由子代理选择修改哪一层实现，并用原用例验证。复测通过后，由子代理按 api-adaptation 的代码复核流程登记支持状态。只有源码或实测能说明原用法必需的能力在目标设备上无法实现时，才用该报告执行撤回。

### 创建或更新 PR

各计划项的发布材料齐备后，主控将材料、本次运行目录、关联 issue 和开发分支交给 [Step 4.2](step4.2-create_pr.md)。发布成功后，结束 SKILL。
