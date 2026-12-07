# API 适配工作备忘 · 2026-11-26

## 1. 适配流程与完整重跑

已将改写后的 api-adaptation Step 2 和 Step 3 同步至 .2.2。Step 2 从原失败断言沿调用链定位根因，写清要改哪个符号、依据是什么；Step 3 在实际加载修复的构建上重跑原断言，再验证共享路径。沿用原有策略分流、CANN 依赖交回、失败续跑和发布约定。

已备份整个 skill，并用未合并的 !49738 实操撤回：关闭 PR 和 issue #6129，删除 fork 与服务器本地开发分支、本批 run_data、1 条 PR 跟踪记录和 2 条分支映射。操作步骤已归档。[撤回说明](../../references/withdraw-pr-and-run.md)

## 2. 两个卷积权重布局 API 的处置

两个目标为 `torch.nn.utils.convert_conv2d_weight_memory_format` 和 `torch.nn.utils.convert_conv3d_weight_memory_format`。匹配到卷积层后，两者都通过 `clone(memory_format=...)` 复制权重。实验改动落在共享的 NPU clone 实现。Ascend 910B4、Ascend 950、RTX 5070 Ti 在这两个目标上各通过 20/20。

**专家结论：这两个 API 按计算类处置，不适配，该实验修复不再推进合入。** 目标用例覆盖了转换后的权重布局，共享 clone 的其他调用方能否消费这种布局仍缺证据。最近核对时实验 PR 仍开放，技术处置与 PR 状态分别记录。[!50277](https://gitcode.com/Ascend/pytorch/merge_requests/50277)

## 3. API 分类和 nightly 新增口径

分类方法初步落地，待验收。作用描述取自对应版本的 PyTorch 官方 API 文档，按用例必须验证的功能区分计算、框架、分布式和图模式。简表及详细边界案例已在本地成文，基于生成器四份专项规范。曾对当时的 434 个新增全名做独立实验，其中 43 个实际尝试过 NPU；这次实验不能代表全量功能验收。

nightly 数据库刷新已上线。新全名首次在同一轮 docs 与 wheel 中同时出现才计入新增；已入库的 API 后续消失时保留下线记录。撤回 4 条不满足首次入库条件的旧记录后，2.16 累计为 **430 个公开全名、410 个正名**。

## 4. 30 个框架类 API 的适配和 GPU 验收

30 项最初以补测启动，19 项首轮通过。同一 PR 随后补上 Event IPC 句柄导出与重建、ShardedGradScaler.scale 的复制同步、execute_on_streams 的迁移层兼容，共使 4 项额外通过。最近核对的提交为 `b198435b`。[!50323](https://gitcode.com/Ascend/pytorch/merge_requests/50323)

| 范围 | 已有证据 | 尚待完成 |
|---|---|---|
| NPU | 23 个 API、123 条用例，910B4 和 950 均为 123/123 | 另 7 项仍待适配或明确支持边界 |
| 原生 GPU | 22 个 API 通过，1 项部分通过，7 项未跑 | Event IPC 的自动转发复测未完成跨进程验证 |

GPU 失败曾涉及不同原因。ShardedGradScaler 用例出现过异常类型预期写错及混合设备同步时机问题。最近一次 5070 Ti 对 7 个改动文件重跑为 38 通过、1 错误，唯一错误来自 Event IPC 的子进程启动；该轮另缺审计归档。验收需让同一份测试在原生 GPU 上验证预期，再比较 NPU 行为。[GPU 失败运行](https://github.com/the-fall-moon/git_test_demo/actions/runs/45640887374)

### Event IPC 的 unittest 错误如何发生

1. GPU 选测器把测试文件加载为 `_gpu_tests.*`，父进程在 `sys.modules` 中注册这个包，可以正常运行普通单进程用例。
2. 跨进程用例把测试模块顶层的 `_ipc_consumer` 作为 `spawn` 的目标。新的 Python 解释器反序列化目标函数时，需要按全名重新导入模块。此次运行没有可供子进程导入的 `_gpu_tests` 包，首个错误是 `ModuleNotFoundError`。
3. 子进程没有执行到 `torch.Event.from_ipc_handle(device, handle)`，也没有发送就绪消息。父进程在 `ready_queue.get(timeout=120)` 等待超时，最终的 `_queue.Empty` 是后果。

可用的修复方向已有 GPU 证据：手工复测入口曾把 `_gpu_tests` 映射到磁盘上的测试目录，并将其父目录加入可继承的导入路径，4 个涉及多进程的文件共 20/20 通过。本次又用仅依赖标准库的最小用例做了对照：普通 unittest 导入通过，只在父进程注册包名时复现同一错误，给子进程提供可导入的同名包后通过。后续验收应使用实际定时转发入口，核对 IPC 握手、JUnit 和审计归档。[手工 GPU 对照运行](https://github.com/the-fall-moon/git_test_demo/actions/runs/45609348059)

## 同期完成的流程修正

- 本机 GPU 请求每三分钟轮询，已补上返修请求目录的识别并改为无窗口运行。可用 GPU 的自动路由已单独提交评审。[路由 PR](https://github.com/the-fall-moon/git_test_demo/pull/2)
- 复盘 2.15 历史 PR 后，已在 .2.2 部署生成器收件核对。Step 2.1 可以依据数据库正名归并；主控下发后，生成器必须收到本轮待生成的全部全名并保持顺序。规则适用于 nightly 和固定版本。服务器 13 项回归测试通过。
