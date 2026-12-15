# AI Review 技术架构

目标运行环境为 Anki 26.8.1、Python 3.13 和 Qt 6.11。卡片解析以 Windows 上的真实 Anki 26.8.1 collection 为验收基线。

## 复习与评分

复习适配层在 Anki 的 collection 执行环境中读取当前 `Card`，并在发起评估前构造不可变的 `CardContext`。快照包含当前卡片和笔记的 ID、卡片序号、笔记类型、模板名称、可见问题文本、必答目标和辅助上下文。

支持的卡片由评分模块将快照中的问题、必答目标及必要上下文与作答组合，再交给后台 AI 请求。会话层应按卡片、复习会话和请求身份核对返回结果。复习面板展示评分建议，用户继续通过 Anki 原生按钮完成复习。

## 卡片目标解析

- `adapters/card_context.py` 读取当前卡片实际使用的模板、字段值和正反面渲染结果。普通卡依据已渲染的条件区块、当前问答方向和可见文本定位答案字段。模板含 `id="answer"` 时，从分隔点起判定答区。空字段、仅作属性的引用和识别出的 Obsidian 回链不进入评分目标。 [Anki 字段替换手册](https://docs.ankiweb.net/manual/templates/fields) · [26.8.1 模板渲染源码](https://github.com/ankitects/anki/blob/26.08.1/rslib/src/template.rs)
- `core/cloze_parser.py` 从 Anki 原生题面取得 `data-ordinal` 和 `data-cloze`，按 `card.ord + 1` 选择当前挖空。每处有效挖空单独进入目标，保留答案内部的逗号和实际文本。同编号嵌套挖空分别提取。其他编号的嵌套内容用占位符保留结构，原文仅作为辅助上下文。 [26.8.1 Cloze 渲染源码](https://github.com/ankitects/anki/blob/26.08.1/rslib/src/cloze.rs)
- 只有原生输入标记的 Cloze 通过 Anki 卡片布局预览在内存中渲染对应字段，预览显式选择当前卡片序号。现有卡片渲染和预览均由 Anki 处理挖空语法。 [26.8.1 Python 渲染入口](https://github.com/ankitects/anki/blob/26.08.1/pylib/anki/template.py) · [26.8.1 预览序号查找](https://github.com/ankitects/anki/blob/26.08.1/rslib/src/notetype/render.rs)
- 自动识别将 `<aside>`、`<details>`、原生 `hint` 过滤结果和 `data-ai-review-context` 中的文本视为补充。背面 `data-ai-review-answer` 或正面原生 `[[type:...]]` 可为普通卡直接指定答案。
- 普通卡也可用 `field_mappings` 按笔记类型配置一个 `answer` 字段及可选的 `context` 字段列表。答字段必须在当前卡片的背面答区静态可见。字段被移除、留空或无法确定时返回 `invalid_mapping`。映射已对应同一笔记类型的另一模板、当前卡片以该字段为题面时，按当前模板的问答方向自动识别。
- 附加字段与答案缺少结构区分且均有内容时，需要显式映射或答案标记。自动识别基于静态 HTML，遇到依赖脚本、仅 CSS 可判定可见性、媒体依赖或缺少原生掩码的 `cloze-only` 时，可能无法确定文本目标。
- 带插图的题面仍可提取可见文本和明确的文本答案。评分请求使用文本，图片本身留在 Anki 题面。仅靠图片出题、答案依赖媒体或需要图像遮挡信息的卡片仍需使用 Anki 原生复习。

## 适配契约

`extract_card_context(card, field_mappings=None) -> CardContext`。仅当 `supported` 为真时发起评分。失败原因由复习适配层映射为界面提示，例如 Enhanced Cloze 当前挖空为空时返回 `empty_cloze_answer`。快照保持纯文本，界面在提交前仅使用支持状态，标准答案保留在 Python 端。

## 验证

`tests/test_card_context.py` 使用 pytest 的临时目录创建真实 collection，并验证 T01–T09、带空补充字段的复杂问答模板、Obsidian 回链、映射失效及反向卡。`tests/test_cloze_parser.py` 验证编号筛选、文本解码与媒体降级。运行测试时先在隔离环境安装 `anki==26.8.1` 及 pytest，再执行：

```powershell
python -m pytest -q tests/test_card_context.py tests/test_cloze_parser.py
```

测试覆盖 Anki 核心渲染与提取。Qt 复习交互和 macOS、Linux 客户端兼容性需分别验收。
