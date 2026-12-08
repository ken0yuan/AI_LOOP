# Step 3：版本控制

torch_npu 和 op-plugin 共用 `data/branch-mapping.json`。按版本组查询本次 `task-branches`，用查到的分支名定位 torch_npu 分支和可继承的插件提交。全部任务已有分支时结束本次任务。有新增任务时，在两仓准备同名开发分支，供 Step 3.1 分发。

## 输入与入口

前置步骤提供本次任务名单和源码位置，任务类型与业务策略由前置步骤确定。

| 输入 | 用途 |
|---|---|
| `data/run_data/<run-id>/basic_information.json` | `torch_npu_latest_source` 指定 torch_npu 源码。`op_plugin_source` 和 `op_plugin_commit` 记录 Step 0 的插件路径和 wheel 基线。 |
| 同一 run-id 下的 `adapt-information.json` | `task-branches` 提供任务名单。续跑时从这里读取已记录的开发分支和 `git-control`。 |
| `data/branch-mapping.json` | 按 Step 0 的 venv 选择版本分组，组内每个任务标识对应一个分支名，该名称同时用于 torch_npu 和 op-plugin |

从 AI_LOOP 根目录运行以下命令。文中的相对路径均以该目录为基准。

```bash
python3 -B scripts/prepare_development_branch.py \
  --basic-information data/run_data/<run-id>/basic_information.json
```

torch_npu 和 op-plugin 各自以官方仓 `upstream` 的默认分支为准。Step 0 应将每个仓库的本地主线和个人仓 `origin` 的同名主线同步到该仓 `upstream` 的最新主线提交。

Step 3 根据本地开发分支和映射表准备本批代码，本地开发分支领先于个人仓时仍可复用。上一批完成 [Step 4.2 的首次发布](step4.2-create_pr.md)后再开始下一批。Step 4.2 将需要发布的开发分支推送到对应仓库的 `origin`。

## 任务与分支的区别

`task-branches`是非空、无重复的任务标识字符串数组，保留原顺序。任务标识与实际Git分支名分别保存：

| 字段或文件 | 示例 | 含义 |
|---|---|---|
| `adapt-information.json.task-branches` | `["foo", "bar", "baz"]` | 本次任务名单 |
| `branch-mapping.json` | `{"nightly": {"foo": "分支A"}, "2.15": {"foo": "分支B"}}` | 两个版本的 foo 分别归各自的分支负责 |
| `adapt-information.json.development-branch` | `"adapt-2.15-set-a31f92c8d570"` | 本批在两个仓库使用的开发分支名 |

同一版本的多个任务可共用一对同名分支。映射用于查找开发代码。各 API 涉及哪个仓库、哪些改动写入 PR，在开发后根据逐 API 结果和各仓的实际差异确定。新分支名为 `adapt-<主次版本或nightly>-set-<标识>`。旧扁平映射归入 `nightly`，已有分支沿用原名。

## 第一步：查询已有任务

沿用现有仓库操作锁，在本次版本组内按任务名单查共享映射。对命中的每个分支名，分别核对两个仓库的本地分支。

| 查询结果 | 处理方式 |
|---|---|
| 有映射，且两仓都有对应分支 | 作为已有任务，需要继承时分别使用各仓分支上的代码 |
| 没有映射 | 作为新增任务 |
| 有映射，torch_npu 分支存在，插件没有本地同名分支 | 按分支名查原批次。Step 4.2 已删除的空分支沿用其记录的插件 SHA；已有插件 PR 时使用回执的提交。旧任务只有 torch_npu 成果时，插件从 Step 0 同步的本地主线（当前为 `master`）开始。 |
| 有映射，但缺少 torch_npu 分支，或记录指向的插件提交无法恢复 | 报出缺少的分支或提交，保留当前工作区 |

准备新分支前，核对两个工作树，保留未提交的改动并处理未完成的 Git 操作。同一分支名被多个任务命中时，在每个仓库中只需合入一次。

## 第二步：按查询结果处理

### 全部任务已有分支

返回`EXISTING_BRANCHES_READY`、`stop-task=true`，退出码0，结束本次任务。保留原任务名单和映射；本次只完成查询，不切换或合并分支，也不进入后续分发、开发和发布。

### 存在新增任务

1. **两仓使用同一个新分支名。** 为本批生成一个在两仓均可用的新名称。没有命中已有任务时，分别从各仓由 Step 0 更新的本地主线开分支。命中已有任务时，各仓从本仓第一个可继承的分支或提交开出新分支，再合入本仓主线和其余依赖。插件没有可继承的提交时直接从插件主线开分支。
2. **登记本批全部新增任务。** 核对两仓均已切到同名开发分支、所需代码已合入，再将全部新增任务登记到共享映射中的这个分支名。已有任务沿用原来的映射。
3. **交付待开发名单。** 在本次 `adapt-information.json` 中把共用分支名写入 `development-branch`。`task-branches` 仅保留新增任务，顺序沿用原名单。

例如 `foo`、`bar` 都是新增 API，两仓都开分支 A，`foo` 和 `bar` 都映射到 A，即使最后只有 `foo` 改了 op-plugin。下次带着已有的 `bar` 开发新增的 `baz` 时，通过 `bar` 查得 A，torch_npu 从 A 开出 B，插件沿用 A 的插件成果；A 只有 torch_npu 成果时，插件从本地主线开出 B。只有 `baz` 新登记到 B，并交给 Step 3.1。

已有任务按分支映射移出本次待开发名单。依赖 PR 的业务测试结论以实际验证结果为准。

两仓分支均准备完成后，返回`BRANCH_READY`、`stop-task=false`，退出码0，进入[Step 3.1：任务分发](step3.1-dispatcher.md)。

## 输出与恢复记录

| 输出字段 | 含义 |
|---|---|
| `status`、`stop-task` | 本次结束，或继续分发 |
| `task-branches` | 全部已有时保留原名单；存在新增时只保留新增任务 |
| `development-branch` | 本次两仓共用的分支名，仅在有新增任务且两仓均准备好时写入 |
| `git-control.head-commit`、`git-control.op-plugin.head-commit` | 本次 Step 3 准备完成时两仓各自的 HEAD，供 Step 3.1 核对当前检出 |
| `git-control.op-plugin-commit` | 本批首次返回 `BRANCH_READY` 时插件开发分支的 HEAD，已包含本次继承的分支改动。Step 4 始终从这个开发前提交比较本批改动。Step 0 的 `basic_information.json.op_plugin_commit` 记录 wheel 对应的提交 |
| `git-control.op-plugin.released-commit` | Step 4.2 清理未使用的插件分支时记录的 SHA，供后续继承或同批恢复 |
| `message` | 本次处理结果 |

续跑同一批时，从本次 `adapt-information.json` 读取 `development-branch` 和 `git-control`。建分支中途打断时，按 `git-control` 已记录的目标分支名和进度在两仓继续，待两仓就绪后再登记映射。

## 冲突与重试

合并冲突时返回`MERGE_CONFLICT`和冲突文件列表，退出码2；保留当前开发分支，映射和任务名单暂不更新。在发生冲突的仓库解决冲突、暂存修改并执行 `git diff --cached --check`。在该仓库根目录完成合并。

```bash
git -c core.editor=true merge --continue
```

冲突已解决、合并提交尚未完成时返回`MERGE_PENDING`，退出码同样为2。其他错误返回`BRANCH_PREPARATION_FAILED`，退出码1，并保留代码和进度。

处理后，使用同一run-id重新执行入口命令。脚本复用原开发分支，补齐剩余合并和记录；重试期间保持原任务选择。

来源任务的记录清理后，保留的来源分支仍可继续使用。重试沿用原开发分支和来源代码，结合 Step 0 准备好的各仓主线继续处理。

依赖 PR 的业务测试和评审更新后的分支同步见 [Step 5](step5-pr_tracking&branch_management.md)。
