# PyTorch 2.16 新增 API 分类统计

取自 `API支持数据_2.16`。统计首次出现在 2.16 的有效正名 API，共 209 个。

## 三级职责分类与 gen 四类交叉表

按正名对齐 2.16 版本表与 Claude 按 gen 标准复核的 209 条记录。

| 原职责分类 | gen 框架类 | gen 计算类 | gen 图模式类 | gen 分布式类 | 已停用留空 | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 分布式 | 0 | 0 | 0 | 122 | 0 | 122 |
| 其他基础计算 | 12 | 9 | 2 | 0 | 0 | 23 |
| **基础计算 / 基础计算** | 0 | 11 | 0 | 0 | 0 | 11 |
| Core | 29 | 0 | 0 | 0 | 0 | 29 |
| 图模式 | 0 | 0 | 21 | 0 | 1 | 22 |
| 工具 | 2 | 0 | 0 | 0 | 0 | 2 |
| **合计** | **43** | **20** | **23** | **122** | **1** | **209** |

按原二级规则，基础计算 / 基础计算的 11 个计为计算类。其他基础计算中另有 9 个被 gen 判为计算类，单独保留用于复核。

## 适配分类总览

| 用例生成类别 | 数据库 API适配分类 | API 数量 |
| --- | --- | ---: |
| 框架类 | 框架类API | 198 |
| 计算类 | 算子类API | 11 |
| 图模式类 | 图模式类API | 0 |
| 分布式类 | 分布式类API | 0 |
| **合计** | | **209** |

按库中已有的 `API适配分类` 计数，类别名称使用 `api-adaptation` 用例交接脚本的映射。下方统计的是三级职责分类，两套分类各自使用库中记录。

## 各一级分类下的三级场景数

按「一级分类 / 细分模块 / 细分场景」去重。同一个场景名出现在不同二级模块下时分别计数。

| 一级分类 | 三级场景数 |
| --- | ---: |
| 分布式 | 12 |
| Core | 8 |
| 基础计算 | 8 |
| 图模式 | 4 |
| 工具 | 2 |
| **合计** | **34** |

## 三级分类明细

| 分类 | 细分模块 | 细分场景 | API 数量 |
| --- | --- | --- | ---: |
| 分布式 | 分布式基础 | 分布式-对称内存 | 11 |
| 分布式 | 分布式基础 | 分布式-算法 | 1 |
| 分布式 | 分布式并行 | 分布式-FSDP | 13 |
| 分布式 | 分布式弹性运行与容错 | 分布式-弹性训练 | 8 |
| 分布式 | 分布式弹性运行与容错 | 分布式-超时监控 | 1 |
| 分布式 | 分布式训练与状态管理 | 分布式-检查点保存 | 14 |
| 分布式 | 分布式通信 | 分布式-c10d后端 | 25 |
| 分布式 | 分布式通信 | 分布式-单边传输 | 9 |
| 分布式 | 分布式通信 | 分布式-进程组 | 9 |
| 分布式 | 分布式通信 | 分布式-通信原语 | 16 |
| 分布式 | 分布式通信 | 分布式训练 | 3 |
| 分布式 | 分布式通信 | 对称内存算子注册 | 12 |
| 基础计算 | 优化器 | 优化器 | 1 |
| 基础计算 | 基础计算 | 随机数管理 | 11 |
| 基础计算 | 张量类方法 | 张量类方法 | 4 |
| 基础计算 | 神经网络 | 注意力机制 | 3 |
| 基础计算 | 神经网络 | 注意力机制(flex) | 2 |
| 基础计算 | 神经网络 | 神经网络函数式API | 10 |
| 基础计算 | 量化 | 量化-工具 | 2 |
| 基础计算 | 顶层算子/类 | 顶层算子/类 | 1 |
| Core | 其他 | 多进程 ✅ | 5 |
| Core | 其他 | 异步并发工具 | 1 |
| Core | 流与事件管理 | 事件 | 2 |
| Core | 设备管理 | CUDA显存管理 | 8 |
| Core | 设备管理 | CUDA流 | 1 |
| Core | 设备管理 | CUDA设备相关 | 4 |
| Core | 设备管理 | MPS设备相关 | 7 |
| Core | 设备管理 | backends | 1 |
| 图模式 | Dynamo编译器 | Dynamo编译器 | 1 |
| 图模式 | FX图变换 | FX图变换 | 1 |
| 图模式 | cuda graph | CUDA图捕获 | 1 |
| 图模式 | 图编译 | 编译器 | 19 |
| 工具 | 工具函数 | FLOP统计 | 1 |
| 工具 | 工具函数 | 环境信息收集 | 1 |
| **合计** | | | **209** |

## 2.16 优先建设建议

按前文的 gen 四类复核结果分组，按原三级分类列建设任务。表内数量只计该行在当前 gen 类别下的 API。四类共 208 个 API，已停用的 `torch.compiler.config.dynamic_shapes` 单列在末尾。优先级在各类内分别排序。**P0** 为建议先做的功能场景，**P1** 为后续补齐的场景，**P2** 为按后端条件或用例需求排期的场景。

PyTorch 2.16 已发布 RC1，官方功能分级计划于 2026 年 12 月 7 日当周公布。本节优先级用于本轮 torch-npu 用例建设。 [PyTorch 2.16 RC1 公告](https://dev-discuss.pytorch.org/t/pytorch-2-16-branch-cut-is-complete-and-rc1-is-produced-for-pytorch/3602)

### 分布式类优先级（122 个 API）

| 优先级 | 原三级分类 | API 数量 | Example 验证问题 |
| --- | --- | ---: | --- |
| P0 | 分布式 / 分布式通信 / 分布式-通信原语 | 16 | 双卡验证归约、分片、交换、批量通信和异步等待。完整 16 个 API 的测试分组见本节下方。 |
| P0 | 分布式 / 分布式并行 / 分布式-FSDP | 13 | 小模型分片训练一步，验证 all-gather、reduce-scatter 输入处理和 unshard 的流顺序，结果对齐基准。 |
| P0 | 分布式 / 分布式训练与状态管理 / 分布式-检查点保存 | 14 | 保存、重新加载并核对张量。用一个小型 MXFP4 样本验证 `QuantizedHuggingFaceStorageReader` 能还原末尾分块。 |
| P1 | 分布式 / 分布式通信 / 分布式-进程组 | 9 | 在正常通信和主动中止时核对 pre、post、abort hook 的触发次数、顺序和注销行为。 |
| P1 | 分布式 / 分布式通信 / 分布式-c10d后端 | 25 | 先验证 Flight Recorder 等 hook 记录的操作和结果，再按后端补上下文、配置和诊断入口。 |
| P1 | 分布式 / 分布式弹性运行与容错 / 分布式-弹性训练 | 8 | 模拟一次 worker 异常退出，检查 rendezvous 事件的序列化往返和错误传播。 |
| P1 | 分布式 / 分布式弹性运行与容错 / 分布式-超时监控 | 1 | 短超时下构造一次未完成的工作，核对 watchdog 是否产生预期诊断。 |
| P1 | 分布式 / 分布式通信 / 分布式训练 | 3 | 设置分布式调试级别及环境变量，验证生效值和恢复默认行为。 |
| P2 | 分布式 / 分布式基础 / 分布式-对称内存 | 11 | 确认窗口和远端缓冲区能力后，再验证注册、映射、注销的生命周期。 |
| P2 | 分布式 / 分布式通信 / 对称内存算子注册 | 12 | 验证 `Window.put` 与 `wait_signal` 的数据可见性，再对照融合 all-gather 矩阵乘结果。 |
| P2 | 分布式 / 分布式通信 / 分布式-单边传输 | 9 | 验证远端缓冲区切片、传输长度和通知边界。 |
| P2 | 分布式 / 分布式基础 / 分布式-算法 | 1 | 接入实际 DDP 通信 hook 场景验证 `DDPCommHookType`，覆盖代表性枚举值。 |

**References** · [集合通信与进程组](https://github.com/pytorch/pytorch/blob/main/docs/source/distributed.md) · [MXFP4 checkpoint 上游回归](https://github.com/pytorch/pytorch/pull/200408) · [对称内存与单边 GEMM](https://dev-discuss.pytorch.org/t/design-question-supporting-one-sided-distributed-gemms-in-dtensor/3336)

#### 分布式-通信原语的 16 个 API

以下名称均以 `torch.distributed.functional_collectives.` 开头。四组共用双卡环境和数据校验代码。

| 建设内容 | 覆盖的 API | Example 验证问题 |
| --- | --- | --- |
| 基础集合通信和显式等待（4 个） | `all_reduce`、`all_gather_single`、`reduce_scatter_single`、`wait_tensor` | 两张卡分别输入 `[1, 2]` 和 `[3, 4]`。等待后，两张卡的求和结果应为 `[4, 6]`，拼接结果应为 `[1, 2, 3, 4]`，归约分片后应分别得到 `[4]` 和 `[6]`。对照 eager 和 `torch.compile` 的结果，检查原始输入保持不变。 |
| 广播和按 rank 交换（3 个） | `broadcast`、`all_to_all_single`、`permute_tensor` | 验证从 rank 1 广播、不等长分片的接收内容和拼接顺序，以及 `[1, 0]` 映射下的双卡交换。 |
| 批量集合通信和批量等待（4 个） | `all_reduce_coalesced`、`all_gather_single_coalesced`、`reduce_scatter_single_coalesced`、`wait_tensors` | 每次通信传两块可区分的张量，等待整组输出后，对比逐张量调用的输出数量、顺序和数值。 |
| 异步结果包装和转换（5 个） | `AsyncCollectiveTensor`、`AsyncCollectiveTensor.wait`、`AsyncCollectiveTensor.trigger_wait`、`AsyncCollectiveTensor.numpy`、`AsyncCollectiveTensor.tolist` | 在 eager 下核对异步返回类型。每条路径使用新的异步结果，验证首次读取、显式等待和列表转换。按同版上游的转换条件核对 `numpy()` 的数组结果或异常。 |

**References** · [Functional Collectives 官方文档](https://docs.pytorch.org/docs/main/distributed/functional_collectives.html) · [上游批量集合通信实现](https://github.com/pytorch/pytorch/blob/main/torch/distributed/_functional_collectives.py)

### 图模式类优先级（23 个 API）

| 优先级 | 原三级分类 | API 数量 | Example 验证问题 |
| --- | --- | ---: | --- |
| P0 | 图模式 / Dynamo编译器 / Dynamo编译器 | 1 | 用 `DynamoTracer` 捕获两种输入形状，写盘后在新进程加载，两种结果均与 eager 对齐。 |
| P0 | 图模式 / 图编译 / 编译器 | 18 | 优先覆盖动态形状和重编译边界，再验证单 rank 编译与产物复用。缓存、日志等配置随后补齐。 |
| P1 | 图模式 / FX图变换 / FX图变换 | 1 | 使用带别名的调用构建小图，核对 `Tracer.wrap_aliases` 的节点调用目标和运行结果。 |
| P2 | 基础计算 / 神经网络 / 注意力机制(flex) | 2 | 按上游支持的后端核对这两项 FlexAttention 内核选项的接收和生效条件。 |
| P2 | 图模式 / cuda graph / CUDA图捕获 | 1 | 先核对原始 CUDA graph exec 句柄入口的适用范围，再安排对应后端的捕获和回放。 |

**References** · [预编译模块与产物加载](https://github.com/pytorch/pytorch/pull/197993) · [单 rank 编译的跨 rank 流处理](https://github.com/pytorch/pytorch/pull/196940) · [FX 官方文档](https://docs.pytorch.org/docs/main/fx.html)

### 计算类优先级（20 个 API）

按既有二级规则，`基础计算 / 基础计算` 下的 11 个 API 明确归为计算类。其他场景的 9 个来自 gen 复核，表中单独标出，供选题时复核。

| 优先级 | 原三级分类 | API 数量 | Example 验证问题 |
| --- | --- | ---: | --- |
| P0 | 基础计算 / 基础计算 / 随机数管理 | 11 | 对照同 key 的可复现性、`split` 和 `fold_in` 的派生行为、原地与非原地接口，以及全局 RNG 状态是否保持不变。 |
| P1 | 基础计算 / 张量类方法 / 张量类方法 | 4 | gen 另判。将 `clamp_min/max` 及原地变体共用一个边界值用例，校验广播、结果及原地更新。 |
| P1 | 基础计算 / 顶层算子/类 / 顶层算子/类 | 1 | gen 另判。对照顶层 `torch.clamp_max` 和对应张量方法的数值结果。 |
| P2 | 基础计算 / 量化 / 量化-工具 | 2 | gen 另判。上游双方向量化实现要求 NVIDIA SM100 或更新 GPU。先用上游支持环境建立单方向、双方向的量化结果和尺度布局基准，再评估 NPU 路径。 |
| P2 | 基础计算 / 神经网络 / 神经网络函数式API | 2 | gen 另判。与量化用例联测 `ScalingAlgorithm` 及 `MXFP_E8M0_RU` 的选项传递和尺度结果。 |

**References** · [显式 key 随机数实现](https://github.com/pytorch/pytorch/blob/main/torch/func/_random.py) · [torch.clamp 官方文档](https://docs.pytorch.org/docs/main/generated/torch.clamp.html) · [双方向量化与硬件条件](https://docs.pytorch.org/docs/main/generated/torch.nn.functional.quantize_tensor_dual.html)

### 框架类优先级（43 个 API）

| 优先级 | 原三级分类 | API 数量 | Example 验证问题 |
| --- | --- | ---: | --- |
| P0 | Core / 其他 / 多进程 | 5 | 核对 `spawn`、`join`、子进程故障回传及共享策略查询。 |
| P0 | 基础计算 / 优化器 / 优化器 | 1 | 用不同 dtype 的优化器状态做加载往返，核对开启与关闭 dtype 保留时的行为。 |
| P1 | Core / 流与事件管理 / 事件 | 2 | 核对 NPU 是否具备事件 IPC；对具备此能力的后端校验句柄导出、跨进程重建和等待。 |
| P1 | Core / 设备管理 / CUDA设备相关 | 4 | 此行也包含通用的 `torch.AcceleratorError` 和 `torch.OutOfMemoryError`，先验证异常类型和捕获；两个 CUDA GDS 接口按对应后端安排。 |
| P1 | 工具 / 工具函数 / FLOP统计 | 1 | 使用一个计数已知的算子组合，核对 `get_unsupported_ops()` 返回的未计数项。 |
| P1 | Core / 其他 / 异步并发工具 | 1 | 验证 `torch.jit.Future` 的完成、取值和异常传播。 |
| P2 | 基础计算 / 神经网络 / 神经网络函数式API | 8 | 将 `ScalingAlgorithm` 的数值成员接口合并做枚举行为检查。 |
| P2 | 基础计算 / 神经网络 / 注意力机制 | 3 | 在适用的 CUDA/cuDNN 环境核对 SDP Python 开关与能力查询的组合。 |
| P2 | Core / 设备管理 / CUDA显存管理 | 8 | 按 CUDA 环境验证 host memory pool、allocator 和设备归属。 |
| P2 | Core / 设备管理 / CUDA流 | 1 | 在对应后端检查 `execute_on_streams` 的流切换和恢复。 |
| P2 | Core / 设备管理 / MPS设备相关 | 7 | 按 MPS 环境验证当前流、默认流、流切换和同步。 |
| P2 | Core / 设备管理 / backends | 1 | 核对 `torch.backends.mps.is_mpp_available()` 与实际能力一致。 |
| P2 | 工具 / 工具函数 / 环境信息收集 | 1 | 在相应 XPU 构建中核对版本字段 `xpu_ops_commit` 的值或空值。 |

**References** · [多进程与 SpawnContext](https://docs.pytorch.org/docs/main/multiprocessing.html) · [torch.Event 跨进程句柄](https://docs.pytorch.org/docs/main/generated/torch.Event.html)

**已停用（1 个）** · 图模式 / 图编译 / 编译器下的 `torch.compiler.config.dynamic_shapes` 沿用原复核结论，保留统计，排期留空。
