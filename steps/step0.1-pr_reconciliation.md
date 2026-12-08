# Step 0.1 同步 PR 与开发记录

## 第一步 同步 PR 状态

```bash
python3 -B scripts/reconcile_prs.py
```

在 AI_LOOP 根目录执行。主流程在每次 Step 0 完成后执行一次，定时任务直接从这里开始。脚本读取 `data/pr-tracking.json`，返回本轮已收尾的 `merged`、仍需重试的 `pending` 和已核实的开放 PR 清单 `open_pr_reviews`。

脚本按以下顺序同步。

1. **核对 PR 状态。** 索引中已标为 `merged` 的条目直接跳过。其余条目按 `run_data` 进入批次，用 `pr_url` 匹配 `torchnpu/pr.json` 或 `opplugin/pr.json` 的 `url`，旧批次兼容根目录的 `pr.json`。同一 `run_data` 的两个 URL 分别查远端并更新各自状态。首次创建索引时从已有发布记录补登。
2. **确认整批合入。** 按 `run_data` 读取 `adapt-information.json` 的 `publish-repositories`。逐仓核对回执、远端来源仓和目标仓、分支、提交及合入结果。已核实合入的条目先记为 `merged_pending`。清单中的另一仓还在发布或评审时，保留数据库和共享映射，下轮继续检查。正常等待不计入 `pending`，已有的开放 PR 继续进入评审。另一张 PR 关闭但未合入时保留该批任务，记录关闭情况。只有清单中每个仓的 PR 都已确认合入，才进入下项。

   旧批次缺少 `publish-repositories` 时，已确认的单仓批次沿用原流程，已有双仓回执的按双仓处理。若只有一份回执且另一仓已有 issue 或发布恢复记录，先核实 Step 4 的发布范围。

3. **按批次回填数据库。** 从本批各仓 `pr.json` 取发布时的 `api-status` 快照，同一 API 正名只回填一次。两个快照中同一 API 的状态冲突时先核实。旧单仓记录缺少快照时读同批 `adapt-information.json`。按来源分支选表，固定版本使用对应版本表（如 `API支持数据_2.15`），nightly 和旧分支使用 `API支持数据`。在该表定位本批负责的对外 API 正名，按下表写入并将 `分类待审核` 设为 `否`。

   | 发布时的 API 状态 | 适配策略 | 是否支持 |
   |---|---|---|
   | 支持 | 已支持 | 支持，已有“API删除，待下线”则保留 |
   | 待适配 | 待适配 | 保留原值 |
   | 补充testcase | 补充testcase | 保留原值 |

4. **完成批次收尾。** nightly 将已批准的新分类写入对应的 `references/api-classification/` 文件，并从 `classification-evidence.jsonl` 清理本批 API 的分类理由。相关新定义仍待审核时保留待办。固定版本沿用已有分类。从 `branch-mapping.json` 对应版本分组移除本批已处理且仍指向本开发分支的任务映射。数据库、分类和映射均收尾成功后，在本批各份 `pr.json` 写入 `cleanup-completed: true`，再将对应索引条目改为 `merged`，保留索引项和批次文件。中断后核对已落库的状态和已清理的映射，补完剩余工作。确认已有标记对应本次整批收尾时，只补齐其余回执标记和索引状态。

**拿到同步结果后，由调用方决定下一步。**

| 脚本结果 | AI_LOOP 主流程 | 定时任务 |
|---|---|---|
| 退出码 0，`complete=true` | 直接进入 [Step 1](step1-analysis_requirements.md) | 按第二步采集 `open_pr_reviews`，清单为空则结束本轮 |
| 退出码 2，`complete=false` | 处理 `pending` 并重跑，同步成功后进入 Step 1 | 采集清单中已核实的开放 PR，报告 `pending` 供重试 |
| 退出码 1，执行失败 | 根据错误原因处理后重跑 | 报告错误并重试 |

## 第二步 生成每个 PR 的评审记录

**仅定时任务执行本步。** 定时入口执行 `python3 -B scripts/reconcile_prs.py --collect-reviews`，一次完成状态同步和逐 PR 采集。`review_batches` 每项对应一个 `run_data`，列出全批 PR 和已采集的 `reviews`。单独重采某张 PR 时使用下方命令。 常规 AI_LOOP 在第一步同步成功后即结束 Step 0.1，直接进入 [Step 1](step1-analysis_requirements.md)。从 `open_pr_reviews` 取目标 PR 的 `pr_record` 作为 `PR_RECORD`，执行：

```bash
python3 -B scripts/reconcile_prs.py --review-comments "$PR_RECORD"
```

脚本分页读取该 PR 的普通评论、行内评论和回复，将 `pr-review-comments.json` 直接写到 `RUN_DIR/torchnpu/` 或 `RUN_DIR/opplugin/`，并读取该目录的 `review-handling.json`。旧批次使用原 `pr.json` 所在目录。每个讨论保留平台返回的原文、作者、评论 ID、更新时间、讨论串 ID、解决状态及已有的文件和行号。文件同时记录 PR 身份、发布提交和采集时的远端提交。`candidate_ids` 标出仍需 Step 5 判断的留言版本，人工留言与机器人留言一并交给 Step 5 按内容处理。已解决、已处理的留言和本流程已登记的答复仍保留在讨论上下文中。

脚本返回文件路径 `review_file` 和候选数 `candidate_count`。开放 PR 即使没有评论也生成一份空清单；只有全部分页读取成功才替换上次记录。读取失败的 PR 报告后留待重试，已关闭或已合入的 PR 结束采集。

逐 PR 采集完成后，按索引中的 `run_data` 分组，依次遍历本轮所有批次。对每个批次，只要任一 PR 有以下待办，就为该批调用一次 [Step 5](step5-pr_tracking&branch_management.md)，一起交付该批全部关联 PR 和已采集的评审记录。该批没有待办就继续下一批。

- **有意见要处理。** 有新增或编辑过的评审意见，或上轮还有修复、答复、GPU 复测结果要跟进。
- **有讨论要补标「已解决」。** GitCode 上的行内讨论仍显示「待解决」，但本地已把这条意见的当前版本记入 `processed`。即使本轮没有新意见（`candidate_count=0`），也交给 Step 5 第四步逐串核对。确认整串都已办完，再标为「已解决」。
- **判断是否需要 AI 检视。** 新 PR 从未发起过检视时，交给 Step 5 发起首检。已有检视记录的 PR，只有上一轮提出了新问题，且这些意见已全部解决，才交给 Step 5 发起一次复审。上一轮没有新增问题或结论为「未发现问题」，该轮检视结束。
- **有新提交、编译或审批进展。** 即使本轮没有新评审意见，也按 Step 5 第五步核对该 PR 当前提交的 `compile` 记录、编译结果和最新审批。

首次发布或发现 PR 的 `head_sha` 更新时，立即核对本次提交是否已发 `compile`。Step 4.2 已发的继续跟踪，遗漏的由 Step 5 回读后补发。只改正文、补互引、回复讨论或重跑定时任务时，提交未变就沿用原记录。

每批处理完就继续下一批。某批遇到无法处理的事项，记下对应的 `run_data`、PR 和原因，继续处理其余批次。遍历完所有批次后，再汇总本轮已处理项和待重试项。

从开始采集到所有批次处理结束，调度器全程持有 `data/.pr-review-cycle.lock`，保证同一时间只有一轮定时任务在处理 PR。

上游测试匹配尚待实现，当前 `upstream_test_overlaps` 为空。
