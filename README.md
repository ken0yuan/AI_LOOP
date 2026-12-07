# AI_LOOP

给定 PyTorch 版本、一批 API 和交付要求，AI_LOOP 准备环境和开发分支，派发 NPU 适配任务，汇总逐 API 的验证结果。任务要求发布时，由主控处理 issue、PR 和合入后的收尾。

[查看主控流程图](docs/workflow.md)

## 首次配置

每人使用自己的 AI_LOOP 工作区和 torch_npu 克隆。首次开工前配三项。

1. **填自己的 fork。** 在本地 [api-defaults.json](api-defaults.json) 把 `torch_npu_fork_repo` 改为 `https://gitcode.com/YOUR_ACCOUNT/pytorch.git`，把 `YOUR_ACCOUNT` 换成自己的 GitCode 账号。`torch_npu_repo` 保持上游 `Ascend/pytorch`。新任务会记录本次 fork；复用已有克隆时，确认 `origin` 指向自己的 fork，`upstream` 指向上游。个人 fork 地址留在本地。 [远端约定](steps/step0-fetch_problems.md#源码仓库远端约定)
2. **登录自己的 GitCode CLI。** 运行 `gitcode auth login`，再用 `gitcode auth status` 确认账号。`gitcode` 负责创建 issue 和 PR，推送分支走 Git。用自己的 Git 凭据确认可以推送到自己的 fork。 [认证与推送](references/gitcode-cli-publishing.md#认证与-push)
3. **配置 nightly 的 OBS 下载。** 默认 wheel 源走公开 OBS，PyTorch 源码走 `pytorch_source_obs` 配置的 `obsutil`。确认 `pytorch_source_obs.downloader.bin` 指向本机可执行的 `obsutil`，如需区域代理，核对 `regional_proxy_endpoint`。按运行账号配置 `obsutil` 的访问权限，凭据保存在本地 `obsutil` 配置里。首次开工可从 AI_LOOP 根目录执行下面的检查，确认 wheel 和配套源码都能列出。 [Nightly 环境准备](steps/step0-fetch_problems.md#nightly-安装包)[obs下载链接](https://support.huaweicloud.com/utiltg-obs/obs_11_0001.html)

```bash
python3 -B scripts/check_nightly_availability.py
```

## 目录结构

```text
AI_LOOP/
├── SKILL.md                        # 主控入口、工作区锁和执行顺序
├── api-defaults.json               # 环境准备的默认配置
├── requirements-default.txt        # 默认 Python 依赖
├── steps/                          # 环境准备、API 筛选、分支管理、派发和 PR 跟踪
├── scripts/                        # 执行各步骤的工具
├── tests/                          # 主控工具的回归测试
├── references/api-classification/  # API 三级分类与人工填写的支持范围初判
├── data/
│   ├── api-support.sqlite3         # API 策略库，按任务版本选表
│   └── run_data/<run-id>/          # 单批任务的环境、API 清单、计划和交接记录
├── templates/                      # issue 和 PR 模板
├── example/                        # 已填写的 PR 正文示例
├── docs/                           # 启动说明、维护记录和协同开发指南
└── run_pr_cycle.py                 # 定时检查开放 PR
```

## 发起一次适配任务

完成首次配置后，从自己的 AI_LOOP 工作区启动 Claude Code 交互会话：

```bash
cd /path/to/your/SKILLS/AI_LOOP
claude --add-dir "$(cd .. && pwd)" --permission-mode acceptEdits \
  --allowedTools 'Read,Glob,Grep,Write,Edit,Bash,Skill,Agent,Task,SendMessage,ToolSearch'
```

在会话中输入目标版本、完整 API 名、验证范围和交付终点。例如：

```text
/ai-loop 针对 PyTorch 2.15，检查 torch.nn.attention.flex_attention.flex_attention 的 NPU 功能用例，补齐缺项并验证输出和反向梯度。本次交付测试结果和 PR 草稿。
```

主控先按 2.15 的策略表核对这个 API 是否进入本批任务。进入开发后，主控把计划项、环境和分支交给 `api-adaptation`；需要补用例时，由它调用 `gen-torch-npu-api-ut`。测试写入本批 torch_npu 开发分支，逐 API 结果交回主控。后台启动和等待子任务的命令见[启动说明](docs/explanations/start-ai-loop.md)，派发时的输入输出见[开发交接](steps/step4-subagent_development.md)。

### 去哪里看进度和结果

打开本次 `data/run_data/<run-id>/`。先看 `basic_information.json` 确认实际版本、环境和源码，再看 `adapt-information.json` 中的任务清单、开发计划和逐 API 状态。查看具体用例及设备报告时，沿适配任务交回的 `api-loop/result.json` 查找。[适配结果说明](../api-adaptation/README.md)

需要 PR 草稿时可对照已有的 [PyTorch 2.15 flex_attention 填写示例](examples/pr-flex-attention-2.15.md)。要求发布并完成发布后，在本次运行目录的 `pr.json` 核对 PR 链接。[PR 交付步骤](steps/step4.2-create_pr.md)

## 定时跟踪 PR

在 AI_LOOP 根目录选择一种运行方式：

```bash
python3 run_pr_cycle.py --once           # 立即检查一次
python3 run_pr_cycle.py --every-hours 1  # 立即检查，之后每小时一次
```

工作区忙时跳过本轮，日志在 `data/pr-review-runs/`。退出 SSH 后需要继续运行时，可用 `nohup python3 run_pr_cycle.py --every-hours 1 > data/pr-cycle.log 2>&1 &`。[PR 跟踪与合入收尾](steps/step0.1-pr_reconciliation.md)

<a id="协作者从哪里改"></a>
<a id="在哪里填写支持范围初判"></a>

## 协同开发指南

维护支持范围初判、用例覆盖规则或适配实现参考，见[协同开发指南](docs/references-development/collaborative-development.md)。

编写和验收适配参考时，见 [References 编写与验收](docs/references-development/README.md)。
