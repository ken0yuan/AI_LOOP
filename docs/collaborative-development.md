# 协同开发指南

我们一共需要协同开发四个部分，主要内容是补充规则，补充用例，少量修改step和skill文档，大量增加references和example，并在现有索引下接入skill。主要可以分为三个问题。主要是补充现有175种api的各自的适配策略。

## 1. 判断哪些功能需要 torch_npu 支持

判断是否需要支持有一个两步划分的过程。AI_LOOP 的references/api-classification 目录下主要进行一个初分，也就是这个分类下的api我们是否需要适配。后续具体的功能，或者一个分类下的api是否真的适配我们放在生成测试用例gen-torch-npu-api-ut这里完成

AI_LOOP主要流程
1. 查看对应分类的references文件（例如references/api-classification/compute.md）下的表格中的条目： torch_npu 是否需要支持（初判）
2. 根据人类经验填写对应分类下的是否需要支持的结论：
   1. 注意，当且仅当当前分类下的api确定**全部都不需要适配**，我们才真正跳过，并且不适配的原因只有和npu无关，而**不是npu硬件能力限制不支持**。
   2. 当部分不支持，这里依旧填是，同时填写不适配原因或部分支持范围这一列
3. 任务完成 

gen-torch-npu-api-ut主要流程
TBD(我认为在经过初筛后，生成测试用例还是就是对于一个api要不覆盖哪些功能，或者一些漏网之鱼api要给出拒绝理由)

## 2. 改进测试用例生成

gen-torch-npu-api-ut
- TBD
- 在我看来这里可以再次细化references，让四个reference文件变成四个文件夹，然后把每个模块中相似的 API 放在这些文件夹下的同一个文件，让每个模块的划分尽量更加细化。
- 如果有些通用规则也可以写在api-adaptation的steps0.1的按目标版本的公开用法编写测试目录下

review-torch-npu-api-ut
**给审核员留一条注意事项。** 改生成器时发现某种用法容易漏测，就在[审核子技能的「场景审核注意事项」](../../api-adaptation/subskill/review-torch-npu-api-ut/SKILL.md#场景审核注意事项)末尾追加一句。写明哪类 API、哪种输入或行为，以及要看哪条断言。例如：

> 对支持 `out=` 的 API，用例验证写回时，有没有在调用后检查传入的输出张量是否等于预期值？

[Step 1](../../api-adaptation/steps/step1-testcase_validation.md) 会把完整 API 名、生成类别和已有的三级分类交给审核员。审核员分别检查应测场景是否覆盖全面、断言是否验证了说明里的用法，并指出漏测的输入或有偏差的断言位置。

## 3. 改进 API 适配代码生成

每个三级分类维护一篇适配文档，如果该分类都无需适配也无需撰写。如果多类api的适配逻辑高度相同，也可以只写一篇。放在 `api-adaptation/references/<一级分类>/<二级模块>/<三级场景>.md`。配套代码放在 `examples/` 下相同的分类路径。如果复用之前的api文档，请在api-adaptation的step2的**合并映射表**写好映射关系，便于后续skill发现这类api时定位参考资料。每篇写清三件事：

1. **定位代码。** 列出这类 API 在 PyTorch/CUDA 和 torch_npu 两侧涉及的目录、文件和关键函数。写清每处负责哪项子功能，以及遇到什么差异才需要改这里。
2. **给出参考案例。** 先选一个 torch_npu 已适配的同类 API，链接代码示例，说明它怎样实现这项功能，以及开发新 API 时应沿用哪些 NPU 编码约定、调用哪些已有接口。如果能找到的话，再列出 PyTorch 源码中这类 API 的 CUDA 实现通常所在的目录或代表性文件，方便开发者按类别查找。
3. **写明场景、输入和注意事项。** 列出会改变行为的输入组合、边界条件，以及结果交给下游时要满足的要求。例如，卷积权重转成 `channels_last` 后，要核对数值和 stride，再让受影响的后续层直接使用转换后的结果，验证它能否接受这种布局。

样板：[CUDA 流适配文档](../../api-adaptation/references/core/设备管理/CUDA流.md) · [从 PyTorch 入口到 ACL 的调用示例](../../api-adaptation/examples/core/设备管理/CUDA流/wait_stream.md)
