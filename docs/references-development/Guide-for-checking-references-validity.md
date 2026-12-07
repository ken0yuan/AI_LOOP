# 用现有 skill 验收 references 和 examples

从已经适配的 API 出发，验证一类 API 的这种分支，我们撰写的 references 和 example 没有问题。暂定使用 **PyTorch nightly**，并且不涉及opplugin（尚未开发好）

## 1. 启动 AI_LOOP，准备 nightly

在 `/home/workspace-ycy/SKILLS` 启动 Claude Code，替换分类名后粘贴。

```text
读取 AI_LOOP/docs/references-development/Guide-for-checking-references-validity.md。用 AI_LOOP 和 api-adaptation 验收「一级分类 / 二级分类 / 三级分类」，全程使用同一次 PyTorch nightly。
先跑本三级分类各篇 example 明确列出的目标 API，再从 nightly 数据库抽同类已支持 API，最多抽同样数量。
先复用或补齐用例，跑原版。再分两个独立会话删减、恢复，每次编译后跑同一套用例。只走 PyTorch 上游逻辑的 API，记录依据并做行为验证。
交回三轮结果和文档缺口。本次止于验收。
```

同一三级分类的 examples 放在同一个目录。改动源文件或适配思路不同时，直接另写一篇；改动相同且适配思路一致的 API 可以共用一篇。每篇标出目标 API 和具体改动范围。每条用例只验证一个目标 API，准备数据的调用和内部算子不计数。按目标 API 去重后有 N 项，就从本次 nightly 的 `API支持数据` 里抽最多 N 个同类其他已支持的公开 API。

主会话从 [AI_LOOP Step 0](../../steps/step0-fetch_problems.md) 取环境和源码，从 [Step 2.1](../../steps/step2.1-api_prepare.md) 取本轮 API 名单及文档，沿用 [Step 4 给 api-adaptation 的交接表](../../steps/step4-subagent_development.md#api-adaptation)。nightly 使用 `API支持数据`。后续读取本批 `basic_information.json` 和已准备好的环境，两次构建只更换 torch-npu wheel。已有 run 可以作为基线来源，实验产物和状态写到本次独立任务。

完成标志是拿到了原版 wheel、配套源码及提交、解释器和加载环境的命令，以及逐 API 的分类与文档。编译沿用本次锁定的子模块。涉及本轮范围外的 op-plugin 改动时，记录该路径尚未完成删减和恢复验收。

## 2. 用 api-adaptation 查用例、补用例、测原版

让主会话按下面的次序调用现有步骤。

| 顺序 | 现有入口 | 交回什么 |
| --- | --- | --- |
| 查 | [api-adaptation Step 0](../../../api-adaptation/steps/step0-testcase_check.md) | 本次 API、正名、生成类别、策略和已有用例。查已合入测试、同批结果和有效的历史用例，核对测试实际经过哪个入口。 |
| 补 | [Step 0.1](../../../api-adaptation/steps/step0.1-testcase_development.md) → `gen-torch-npu-api-ut` | 复用已有用例，只补缺失的公开用法。沿用 Step 0.1 的交接和单项生成规范。 |
| 跑 | Step 0.1 的 NPU unittest 入口 | 原版实测、测试与 helper 的快照、原始日志、退出码和 JUnit。 |
| 审 | [Step 1](../../../api-adaptation/steps/step1-testcase_validation.md) 的独立 Explore 审核 | 每个公开用法的覆盖、断言和实际执行路径。需要 GPU 对照的按 Step 1.1 交同一快照。 |

Step 0 遇到 `已支持` 会正常走 Step 4 汇总，正式 Step 0.1 交接脚本只接收符合其路由条件的项目。反向验收仍要复查这类 API 的实际用例。已有合格用例就重跑。需要补测时，**独立调用现有 `gen-torch-npu-api-ut`**，沿用 Step 0.1 的公开用法规则和单项运行入口，再交同一个审核子技能。交接给生成器时带完整 API、已确定的四类生成类别、夜版文档、配套源码和目标用例目录。实验补测保留数据库的支持策略。

三个阶段都启用 `TORCH_NPU_FALLBACK_CPU_DISABLE=1`，结合日志和设备活动核对手写路径。CPU 可以生成对照值，被测调用要实际在 NPU 执行。用例从用户公开入口进入。有专项适配的，确认能命中目标实现；纯 PyTorch 路径做公开行为验证，记录上游实现依据。以 Adam 为例，想验显式 foreach 更新，就用 NPU 参数调用 `torch.optim.Adam(..., foreach=True)` 和 `step()`，确认原版确实命中目标重载或内核。测试数值一样时，执行证据仍可以区分专用内核和 NPU 上的逐张量路径。

完成标志是 Step 1 已审核，原版目标用法跑到了，测试、helper 和输入已锁定。看到全跳过、提前报错或目标分支未命中，就回到这一节处理。

## 3. 会话 A 删除，沿用 Step 3 编译复测

用 [api-adaptation Step 2 的三级分类索引](../../../api-adaptation/steps/step2-scheme_design.md#按三级分类查适配参考) 找到 references 和 examples。主会话将已对齐的源码复制到实验工作区，给删除会话本批 API、原版用例和执行证据，以及对应的 references 和 examples。会话 A 可直接收到下面这段。

```text
按本批 API 清单和已给的分类 references、examples，在这个隔离副本实际撤掉目标 NPU 适配。
沿原版执行路径查源注册、包装和实现，列出每个 API 涉及的改动及共享依赖。
证明目标适配已从源码撤掉。保留会在目标调用之前执行、与本次删除无关的代码。
交回删减源树和按 API 或共用实现列出的变更清单。
```

主会话按 [Step 3 的构建和复测](../../../api-adaptation/steps/step3-code_development.md#第二步构建并确认本次实现已加载) 操作。按本分支流程编译，用 AI_LOOP 的 `task_torchnpu_wheel.py` 按实验 run 归档本轮 wheel。用 Step 0 提供的 `activate` 加载环境和 `python` 安装归档包，确认实际加载后，用 Step 0.1 的 unittest 入口重跑冻结的用例。保留本次 wheel、日志、JUnit 和目标路径证据。按实验实际写结果。对 `已支持` 的项目，直接复用现有快照和 unittest 入口，不需要构造一条正式的待适配记录来登记实验结果。

完成标志是源码中的目标适配确实被撤掉，实测也出现了对应变化。预期可能是公开调用到目标处失败，也可能是原专用注册、批量内核消失而由其他 NPU 实现完成。若用例提前卡在初始化，或分派、设备路径都没有变化，先查用例到底经过哪里、删除是否完整。

## 4. 会话 B 恢复，再走同一个 Step 3

结束 A。主会话开启新的 Claude Code 会话和隔离工作区，给 B 删减副本、冻结用例以及分类 references 和 examples。B 的可访问目录应排除原始实现、原仓历史、删除 diff 和 A 的会话材料。用下面这段交接。

```text
从当前删减源码出发，用给定的分类 references 和 examples 做回本批 API 的 NPU 适配。
直接修改源码，交回涉及的文件、符号及复用的 NPU 实现。沿用给定的验收用例和目标 nightly。
遇到文档说不清、需要查看原实现的问题，记录卡在哪个文件、符号或约定。
```

主会话核对 B 的源码后，仍按 Step 3 编译、归档和安装新 wheel，再用 Step 0.1 的同一入口跑原快照。按 Step 1 的标准核对三轮 NPU 结果。补过用例或 helper 就重新建原版基线，再重跑删减版和恢复版。

逐 API 交回原版、删减版和恢复版分别跑到了什么、目标适配有没有恢复，以及恢复者在哪一步需要更具体的文档。共享实现可以同批删和恢复，清单里的公开用法逐项核对。验收结论覆盖本批实际验证的 API 和路径。复用了共享 nightly 环境时，实验结束装回第 1 步锁定的原版 torch-npu wheel，核对导入后按 AI_LOOP 的原流程退锁。
