# AI_LOOP 与 api-adaptation 工作记录

日期：2026-11-16（北京时间）。本记录合并当天相关会话的已完成工作、实际验证和待办，不将方案讨论计为已实现功能。

## 1. 修复 nightly 获取链路

根据更新后的官方流水线配置，修正原下载地址无法取得新套包的问题。wheel 与 PyTorch 源码分别从对应的 OBS 缓存读取，适配公开读取方式，并将源码下载配置与 wheel 配置分开保存。

- wheel 缓存：`obs://pytorch-torchnpu/7day-cache/`。
- 源码缓存：`obs://pytorch-ci-cache/7day-cache/`。
- 新增只读 nightly 可用性检查，可判断是否有更新及套包是否过旧，不因查询本身修改现有环境。
- 2026-11-16 14:28 完成上传的配套套包及源码已下载校验；PyTorch 源码前缀为 `cebf82915f`，torch-npu 提交前缀为 `147abdd56f`。
- 迁移三个已有任务的下载配置，保留其现有有效环境及已有输入。
- 此阶段 AI_LOOP 的 294 项回归通过。该数量属于当时的验证范围，不代表随后所有改动的最终全量测试数。

主要涉及 `api-defaults.json`、Step 0、nightly 检查、源码及 wheel 下载、OBS 读取和对应测试。

## 2. api-adaptation Step 1 接入真实 GPU 验证

打通“服务器导出用例 → 本机提交 → WSL GPU 执行 → 本机取得报告 → 回传服务器”的链路，解决服务器无法直接登录 GitHub的问题。

- 增加 GPU 导出、提交、续取、审计和导入工具，以及本机桥接工具和使用说明。
- 增加服务器侧 GPU 求助请求入口，由本机主控处理后回传；已提交的运行可中断续取。
- 核验运行编号、文件范围、文件哈希及设备执行事实后，将结果合入 `device_validation.cuda`，保留原有 NPU 记录。
- 工具改动阶段服务器侧 49 项单元测试通过。
- 先用三个 API 的 32 项用例实测中转，GPU 为 32 通过、0 失败、0 跳过；随后 NPU 同批 32 项也全部通过。
- 这批验证中，`torch.utils._pytree.tree_map_with_path` 被数据库标记为非对外入口，正式状态回填被拒绝。报告保留，不能把双端通过写成状态回填已经完成。

首轮 GPU 运行：[GitHub Actions 43798919213](https://github.com/the-fall-moon/git_test_demo/actions/runs/43798919213)。

## 3. 服务器 Claude Code 实际跑通到正式 issue 与 PR

按用户指定，仅为以下两个 API 补充功能测试，由服务器侧 Claude Code 执行 AI_LOOP，主控处理 GPU 求助、监督与材料核对：

- `torch.export.exported_program.ModuleCallEntry`。
- `torch.export.exported_program.ModuleCallSignature`。

源码准备确实更新了 upstream 主线：本地主线从落后 82 个提交更新到本次当时的 `a9e7232a30`，开发分支基于该主线创建。

| API | 最终 NPU | 最终 GPU |
|---|---:|---:|
| ModuleCallEntry | 11 通过 | 11 通过 |
| ModuleCallSignature | 9 通过 | 9 通过 |
| 合计 | 20 通过，0 失败，0 跳过 | 20 通过，0 失败，0 跳过 |

实际交付：

- [官方 issue #6129](https://gitcode.com/Ascend/pytorch/issues/6129)，创建于 15:35。
- [官方 PR !49738](https://gitcode.com/Ascend/pytorch/merge_requests/49738)，创建于 16:40。
- 来源为 `ken0yuan/pytorch` 的 `adapt-set-633d5e250fcc` 分支，目标为 `Ascend/pytorch:master`。
- 测试代码提交为 `d3500dcecb26b620cd230eb519884bbf29800451`；新增两个测试文件，共 485 行。
- [固定提交的证据索引](https://gitcode.com/ken0yuan/pytorch/blob/1f333c9b4debf6918ade4f52250d613fc9369788/evidence/README.md)，保存 NPU/GPU 日志、JUnit、环境及设备审计、文件哈希和历史轮次。
- [最终 GPU 运行 43831053501](https://github.com/the-fall-moon/git_test_demo/actions/runs/43831053501)。两端使用不同框架构建，报告已注明版本差异。

发布回读时 PR 为 open、尚未合入，带 `ascend-cla/no` 标签，官方 CI 尚待确认。这里记录当时的回执状态，本次汇总没有重新查询远端当前状态。

双端实测通过成立，但事后发现生成时只读取仓库 `test/api_supplement/README.md` 前 90 行，未完整遵循规范：测试方法缺少规定的 API 名称前缀；无可用 NPU/GPU 时仍会回退 CPU。上述遗漏已纳入待办，不将 PR 已提交等同于规范符合性全部完成。

## 4. 分类材料改为跨运行保存

将分类原因及候选定义统一保存到 `data/api-classification/classification-evidence.jsonl`。分类补全与实际适配可以分属不同运行，后续仍能找到依据；官方文档缓存继续按运行保存。

同步修改补全脚本、合入收尾脚本、Step 2.1、Step 0.1 及相关分类参考文档。合入收尾只删除对应 API 的分类原因，其他条目继续保留。

已迁移旧运行目录中 17 条 API 原因；共享文件现有 177 条 API 原因、7 条候选定义，共 184 条记录。相关 43 项测试通过。

## 5. 支持单 API、多 API 与本轮最新新增 API 输入

按照用户先修改的流程文字，对齐初始化、任务选择脚本及说明：

- `--api` 接收一个或多个名称，不设固定数量上限；逐个校验，描述保留整组名称，运行目录以第一个 API 命名。
- `--new-apis` 使用 `adapt-new-<日期>`，描述固定为 `New API needs adaptation`。
- 准备日志将原 `api` 字符串调整为 `apis` 数组，并增加 `new_apis` 标记。
- 名称校验允许显式短名称；多个名称中后续未登记的反引号名称会报缺项，不再静默漏掉。
- 最新模式只读取本次运行实际新增入库的名称；取消一度误加的“首次出现版本相同就入选”逻辑，避免每天重复下发同版本旧条目。
- `api-refresh/new-apis.json` 继续作为字段补全名单；另存 `api-refresh/added-apis.json`，记录本轮真正插入的新行。内部转对外及恢复上线不计为实际插入的新行。
- 同一运行重跑保留本轮新增名单；新运行没有新增时保存空名单。任务选择继续沿用下线过滤、正名去重、适配策略检查和已有任务映射复用。

这部分前后两轮合计修改 10 个文件，最终 112 项相关测试通过，无失败、无跳过。修复已回写 `.2.2`；本会话尚未为这些技能改动提交或推送 Git。

## 6. 完成运行复盘并整理 11 项后续任务

本次完整任务覆盖约 85 分钟，首次写入测试文件前约 23.5 分钟，服务器工具调用约 234 次，模型请求累计耗时约 56.5 分钟；最终 NPU/GPU JUnit 分别约 9.30 秒和 2.13 秒。各指标范围不同且有重叠，不直接相加。

主要问题是全库维护拖延小批任务、规范和静态检查后置导致返工、报告与发布事务由模型临时处理，以及跨机器进度和恢复不一致。还确认：主控与子流程对待适配项的结束条件不一致；状态回写脚本对测试数、全跳过及实际设备的事实核验不足。这些均未在本次汇总中修复。

后续任务清单已扩为 11 项，并按用户要求排序，保留原编号：

| 顺序 | 编号 | 任务 |
|---|---:|---|
| 优先 1 | 10 | 固定可恢复的 PR 发布流程 |
| 优先 2 | 6 | 完整读取仓库规范，前置审查和静态检查 |
| 优先 3 | 7 | 自动生成双端报告及验证材料 |
| 优先 4 | 1 | 减少流程规则重复维护 |
| 优先 5 | 4 | 自动核验关键执行事实后再记录支持 |
| 优先 6 | 11 | 独立 PR 持续跟进组件，处理评审与合入收尾 |
| 优先 7 | 8 | 减少重复阅读与过长上下文 |
| 暂时不重要 | 2 | 一个 issue 对应多个 PR |
| 暂时不重要 | 3 | 对齐待适配项的结束条件 |
| 暂时不重要 | 5 | 小批适配不等待无关全量维护 |
| 暂时不重要 | 9 | 统一跨机器进度与恢复 |

独立 PR 持续跟进组件目前完成方案和任务记录，尚未开发，也未创建定时任务。具体范围与验收标准以服务器 `AI_LOOP/docs/development-records/follow-up-tasks.md` 为准。

## 记录来源

- [完善 API 用例分类流程](codex://threads/01a1ce71-596a-73c1-a105-25c3a6349f35)。
- [调整 api-adaptation 的 step1](codex://threads/01a1e25d-9cf7-73f0-b309-e9e34f4935d5)。
- [设计 PR 提交信息监控 Skill](codex://threads/01a1e39d-eb29-75a2-871e-8acbc6fa76bf)。

此前 11 月 13 日的 CPU 中转验证和 GitHub 技能仓库发布不计作今天的新成果。
