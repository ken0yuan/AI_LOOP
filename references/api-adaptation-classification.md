# API 适配分类规则

[Step 2.1](../steps/step2.1-api_prepare.md) 补全正名的 `API适配分类` 时，用对应版本 PyTorch 官方文档说明 API 的作用，用一条能检验该作用的断言选择初类。`分类 / 细分模块 / 细分场景` 描述职责层级，按各自的规则填写。已有适配分类（含 `专项适配API`）沿用。

## 从 API 参考条目提取测试点

1. **定位条目。** 优先读本批版本的 PyTorch API Reference。函数看说明、参数、返回值、备注和示例；方法、属性、枚举、选项类也看所属类的成员说明，以及其他官方条目中点名该对象的参数或返回值。别名可复用已确认正名的文档。
2. **写出用途。** 按参考文档的形式简述“它对什么对象做什么，调用者能观察到什么”。保留影响结论的条件，例如指定的目标 rank、原地更新或上下文退出时机。几处文档共同说明一项行为时，可综合转述并附条目链接。
3. **写出核心断言。** 给出有区分力的输入或初始状态，以及调用后应当出现的结果。设想实现漏掉了文档承诺的动作：如果这条断言仍会通过，就换一个观察点。
4. **选初类。** 用下面四份专项规范核对这条断言。名称用于定位文档；源码、dispatcher 轨迹及 NPU 结果分别说明实现路径和设备表现。它们可在后续核验时使用，API 用途的依据仅取自 PyTorch 官方文档。

只有索引名、签名或所属模块时，记录已查到的文档位置和缺失的行为说明。多个类别都说得通且文档无法确定主责时，写明哪两种测试目标尚难区分。这两种情况都将适配分类留空待审核；“待审核”写在审核说明中，字段内不新增枚举值。

## 生成器四份专项规范的分类细则

来源为同级 skill `gen-torch-npu-api-ut/`。以下路径及行号相对该目录。引文保留生成器原句，后面的适用范围和验收要点按 Step 2.1 初分所需整理。生成器主文档 `SKILL.md` 第 49–54 行规定，用户明确指定的类别决定本次生成路由。本文用于补全缺失的初类；具体 API 的用途仍从本批 PyTorch 官方文档提取。

### 计算类 · `算子类API`

> API 的主要职责是**对张量数据做数值变换或构造**？

出处为 `references/COMPUTE_API_UT.md` 第 18 行。适用范围见第 5–18 行，覆盖维度与断言见第 22–53 行。

| 生成器列举的范围 | 从用例中看什么 |
|---|---|
| 逐元素、规约、矩阵与线性代数、FFT、神经网络数值运算 | 按文档给定输入和参数，核对数值、输出形状和类型。浮点结果可在 CPU 与 NPU 两侧执行且具有可比性时，以 CPU 结果作参考。 |
| 张量创建、变形、拼接及 `Tensor.to`、`view` 等方法 | 核对文档承诺的值、形状、类型、设备或布局。规约要看维度，二元运算要看广播，原地或 `out=` 形式要看指定对象实际写入的结果。 |

数据库沿用名称 `算子类API`。生成器按张量职责选类；“入口是否直接分发到注册算子”属于另一个实现问题。

### 框架类 · `框架类API`

> API 的主要职责是**处理张量数值**还是**管理框架状态/行为**？前者走主技能，后者走本文。

出处为 `references/FRAMEWORK_API_UT.md` 第 20 行。A/B 两类及选择条件见第 24–40 行，各类工具的断言见第 220–334 行。

| 生成器子类 | 适用范围与验收要点 |
|---|---|
| A · 纯 Python 工具 | 日志、注册状态、JIT 查询、FX 工具等。检查返回内容或可观察的副作用。例如日志是否只发出一次，或基础追踪工具是否生成有节点的图对象。此类行为可在单进程验证。 |
| B · 硬件感知工具 | 自动混合精度、自动求导、profiler、Event/Stream 等。观察上下文进出前后的状态、设备上的事件顺序或采集结果。同步要能从跨流数据依赖看出生效；梯度和 dtype 可以作为框架行为的观察量。 |

生成器把 `torch.autograd.grad` 列为框架工具，即使用例要比较浮点梯度也适用框架规范。状态保存、加载和续跑的用例还应观察恢复后的行为。

### 分布式类 · `分布式类API`

> 除上述纯工具类外，所有分布式相关 API 默认使用多卡 NPU + HCCL 测试

出处为 `references/DISTRIBUTED_API_UT.md` 第 30 行。纯工具的条件见第 15–26 行，具体例外见第 46–56 行。主文档从 `torch.distributed` 命名空间给出典型入口；其他命名空间中的候选项，要从官方文档指出实际的分布式职责。

| 生成器划出的场景 | 如何验收 |
|---|---|
| 集合通信、点对点通信、进程组、Work 异步句柄、DTensor 分片、设备网格及依赖多 rank 的 FSDP 行为 | 默认多进程、多卡 HCCL，各 rank 绑定设备并建立进程组。检查哪些 rank 参与、各自收到什么或对应哪一片数据。`Work.wait` 要在真实异步通信中检验。 |
| 纯 Python 工具、装饰器与状态机、元数据构造 | 同时满足只操作本地对象、无需跨进程通信和通信后端时，可单进程验证。例如规范中的 `TensorMeta`、`contract` 和 `_get_registry`。 |
| 规范单列的 Store 构造与键值行为 | `FileStore`、`TCPStore`、`PrefixStore` 在特殊说明中列为单进程场景。这是对具体对象的明确处理，也适用于其 C++ 绑定构造器。 |

### 图模式类 · `图模式类API`

> 本类关注 API 在图捕获、编译、缓存或回放下的外部行为，不因 API 名称中包含 `graph` 就自动将其视为图模式类

出处为 `references/GRAPH_API_UT.md` 第 26 行。五种策略见第 30–42 行，配置、IR 和编译入口的细则见第 405–434 行。

| 生成器策略 | 入口或目标 | 核心断言 |
|---|---|---|
| A | 普通张量 API 经 `torch.compile` 执行 | 相同输入下比较 NPU eager 与 NPU 图执行结果，并确认覆盖了目标编译路径。 |
| B | 显式图生命周期 | 按入口验证 capture、replay、reset 或 update 的效果，例如更新输入后回放得到新的预期结果。 |
| C | 状态、配置、上下文 | 核对进入、退出和恢复。有明确图语义时，在对应作用域中检查其对捕获、编译或执行的实际影响。 |
| D | 注册表、FX/IR、图内部工具 | 直接调用目标，检查注册项、节点类型、目标、输入关系或图执行结果。目标影响后续编译时再补最小图集成。 |
| E | 编译入口、backend 基础设施 | 直接调用入口并运行返回的编译产物，与原图或公开语义对照。入口外再套一次编译会混淆被测路径。 |

图模式目标涉及真实跨进程通信时，同时采用分布式规范里的 HCCL、rank 设备绑定和进程组清理要求。使用两份规范可以支持同一个图模式目标。见 `references/GRAPH_API_UT.md` 第 475–479 行。

## 两类都说得通时，怎么判断

先用生成器已经给出的边界。以下三组来自主文档第 49–54 行以及图模式专项第 16–26、475–479 行。

| 同一入口或场景 | 按这项功能验收 | 按另一项功能验收 |
|---|---|---|
| 普通张量运算，如 `torch.add` | 验证 eager 加法的数值与广播，选**计算类**。 | 明确要求验证该运算经 NPU 编译后的行为，选**图模式类 A**。 |
| FX 追踪及图工具 | 生成器把 `torch.fx.symbolic_trace` 的基础工具用例列在**框架类 A**，检查能得到含节点的 GraphModule。 | 目标若是特定追踪规则能否改变调用节点或依赖，按**图模式类 D**检查具体结构。 |
| 编译图中的集合通信 | 验证各 rank 的归约值与接收方，选**分布式类**。 | 明确验证含真实通信的图能否编译、执行或回放，选**图模式类**，并叠加分布式多卡规范。 |

### 专项规范没有点名的入口

先定位完整入口和文档规定的调用条件。同一个类的构造方法、训练时的前向计算、转换模块的类方法，各自可以有不同的验收目标。对配置项，查实际消费它的接口；对返回对象的工厂，查工厂本身承诺交付什么。

把两个候选类别各写成一条可观察的断言，再问：**假如第一条断言通过，第二条失败，文档承诺的主要功能还成立吗？** 例如各 rank 分别编译、分别计算，都可能得到正确数值；这组结果仍无法证明“在一个 rank 编译的图能在另一个 rank 复用”。挑选能暴露这类错误的断言决定初类。另一个现象若也由文档明确承诺，可作为补充断言；若它只是运行条件，写入用例前置条件。

| 容易混淆的入口 | 哪种测试可能误判 | 能区分的断言及建议初类 |
|---|---|---|
| `Tensor.contiguous(memory_format=…)` 与 `convert_conv2d_weight_memory_format` 都涉及布局 | 只比较转换前后的元素值，原样返回也可能通过。 | 对前者，给一个不满足目标格式的张量，检查返回张量值相同且满足目标格式，初分**计算类**。对后者，在同一模块树放入目标卷积和一个有四维权重的非目标模块，检查原模块中两处权重各自的布局；错误地转换所有四维权重就会暴露，初分**框架类**。[张量方法](https://docs.pytorch.org/docs/main/generated/torch.Tensor.contiguous.html) · [模块转换函数](https://docs.pytorch.org/docs/main/generated/torch.nn.utils.convert_conv2d_weight_memory_format.html) |
| `torch.nn.SyncBatchNorm` 的训练前向既做数值归一化，又同步统计量 | 单卡测试，或各 rank 恰好具有相同的局部统计量，可能让只使用本地统计量的实现通过。 | 让同组两个 rank 的局部均值不同。按合并样本计算均值和方差，分别核对两端输出。训练前向的区别在于使用组内统计量，初分**分布式类**。同一类的 `convert_sync_batchnorm` 承诺转换模型中的层，可检查嵌套 BatchNorm 层都被替换，以及根节点本身是 BatchNorm 时返回新层，初分**框架类**。[训练行为及转换方法](https://docs.pytorch.org/docs/main/generated/torch.nn.SyncBatchNorm.html) |
| `torch.fx.Tracer.wrap_aliases` 看起来是普通布尔开关 | 写入 `True` 再读回，即使 tracer 完全忽略它也会通过。 | 在函数的定义模块把它注册为叶函数，从另一模块通过导入别名调用。比较两次追踪：关闭时展开函数体，开启时保留对该函数的调用节点。决定类别的是 FX 图中记录的调用，初分**图模式类**。[FX 官方文档中对别名追踪的说明](https://docs.pytorch.org/docs/main/fx.html#torch.fx.wrap) |
| `torch.compiler.config.compile_on_one_rank` 同时涉及 rank 和编译 | 即使每个 rank 都重新编译，相同输入的输出仍可能完全一致。 | 启用选项，让编译目标用到随 rank 变化的设备或进程组信息。在一个 rank 编译，把同一产物交给另一个 rank 执行，核对其使用当地运行信息并得到该 rank 的预期结果。核心是编译产物可跨 rank 复用，初分**图模式类**；多个 rank 是验证这一承诺的必要条件。[编译器配置条目](https://docs.pytorch.org/docs/main/user_guide/torch_compiler/torch.compiler.config.html#torch.compiler.config.compile_on_one_rank) |

还有一种情况是**文档明确说明某个选项已停用**。例如当前 `main` 把 `torch.compiler.config.dynamic_shapes` 标为已不再使用的历史选项。本版本若有同样说明，记录“文档标明已停用”；若找不到现行功能来支持四类初分，适配分类留空待审核。读写成功只能证明属性可访问，不能据此写出“切换后应改变动态图编译”的断言。既有类别及支持状态仍按原流程处理。[编译器配置条目](https://docs.pytorch.org/docs/main/user_guide/torch_compiler/torch.compiler.config.html#torch.compiler.config.dynamic_shapes)

文档明确、设备暂时跑不了时，可以给出有依据的初类，并单独记录未执行的测试。若文档支持两项独立功能，却没有足够信息确定哪项是该入口的主要承诺，则在本轮说明中写出两个候选及各自断言，留空待审核。四类之间没有固定优先顺序。

## 参考条目示例

以下用途取自 PyTorch 官方 `main` 参考文档；“核心断言”是据此设计的用例示例。实际任务采用本批版本或本轮已缓存的文档。

| API | 文档描述的作用 | 核心断言与初类 |
|---|---|---|
| `torch.empty` | 按指定大小构造张量，数据通常未初始化。[API Reference](https://docs.pytorch.org/docs/main/generated/torch.empty.html) | 请求形状 `(2, 3)` 和类型 `float32`，检查实际形状和类型。任意元素值不作预期。**计算类**。 |
| `torch.no_grad` | 上下文中普通计算的输出关闭梯度跟踪；接受 `requires_grad` 参数的工厂函数有单独约定。[API Reference](https://docs.pytorch.org/docs/main/generated/torch.no_grad.html) | 在梯度已启用且输入需要梯度时，同一乘法在上下文内产生的结果不需要梯度，退出后再次计算的结果需要梯度。**框架类**。 |
| `torch.nn.utils.convert_conv2d_weight_memory_format` | 在给定模块中转换二维卷积权重的内存格式，返回更新后的原模块。[API Reference](https://docs.pytorch.org/docs/main/generated/torch.nn.utils.convert_conv2d_weight_memory_format.html) | 构造包含目标卷积层和非目标层的模块，选用能区分两种布局的权重形状。检查原模块中目标权重的布局变化、值保持及非目标层保持原状。模块选择和更新是主要功能，初分**框架类**。 |
| `torch.distributed.all_reduce` | 在参与进程之间归约，所有参与进程都得到最终结果。[API Reference](https://docs.pytorch.org/docs/main/distributed.html#torch.distributed.all_reduce) | 两个 rank 分别输入 2 和 3，执行求和后，两端的输入张量都应变成 5。**分布式类**。 |
| `torch.distributed.distributed_c10d.WaitSignalOptions` | 为 `Window.wait_signal` 提供超时及后端提示。默认超时哨兵为 −1 毫秒，表示沿用进程组超时。[选项条目](https://docs.pytorch.org/docs/main/distributed.html#torch.distributed.distributed_c10d.WaitSignalOptions) · [使用该选项的方法](https://docs.pytorch.org/docs/main/distributed.html#torch.distributed.distributed_c10d.Window.wait_signal) | 检查选项的默认超时与显式设置。若要证明等待操作实际采用该超时，还要在等待指定对端信号时观察超时行为。**分布式类**。 |
| `torch.fx.Node.replace_all_uses_with` | 将图中对当前节点的使用替换为对指定节点的使用。[API Reference](https://docs.pytorch.org/docs/main/fx.html#torch.fx.Node.replace_all_uses_with) | 让两个节点都引用旧节点，按默认参数替换后检查这两处输入都指向新节点。只检查最终数值可能漏掉未替换的边。**图模式类**。 |

对重点或易混淆的 API，在本轮说明中可沿用上述条目格式，给出全名、文档用途与链接、核心断言、初类和仍缺的依据。
