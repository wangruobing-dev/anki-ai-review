# AI Review for Anki

AI Review 是 Anki 桌面插件，可根据用户输入的答案给出 AI 评分建议；最终评分仍由用户使用 Anki 原生按钮选择。

## 功能特点

- 根据语义评估答案并建议 Anki 评分，最终由用户选择。
- 识别受支持普通卡和 Cloze 卡的当前考查目标，包括同编号多个挖空。
- 支持标准卡字段映射、自定义评分提示词，以及独立设置界面和 AI 回复语言。
- 复习面板默认以悬浮窗显示，可拖动标题栏移动、拖动右下角缩放，位置、大小与不透明度可在设置中精确配置；也可切换回卡片底部弹出的传统模式。
- 支持 OpenAI 兼容服务和连接测试，包括 DeepSeek。

## 安装与设置

目标环境为 Anki 26.8.1（Python 3.13、Qt 6.11）。Windows 已完成隔离 GUI 验证；macOS、Linux 尚需实机验证，移动端不在支持范围。

1. 下载 [AI Review v1.0.1](https://github.com/wangruobing-dev/anki-ai-review/releases/download/v1.0.1/ai-review-1.0.1.ankiaddon)，用 Anki 打开安装包后重启 Anki。
2. 在工具菜单打开 AI Review 设置，填写兼容 Chat Completions 的地址、模型和所需密钥，保存并测试连接。例如 DeepSeek 可使用 `https://api.deepseek.com` 和模型 `deepseek-flash`；OpenAI 地址可使用 `https://api.openai.com/v1`。
3. 复习支持的卡片时输入答案，点击评估或按默认快捷键 `Ctrl+Enter`。查看建议后，使用 Anki 原生按钮评分。不支持的卡片仍可正常复习。

服务商字段是标签，地址和模型决定实际服务；接口参数支持情况因服务而异。界面语言与 AI 回复语言分别设置。界面语言选择“自动”时跟随 Anki。设置中可恢复默认评分提示词，“关于”页提供本地帮助。

## v1.1.0 本地开发版

v1.1.0 可在本地构建，尚未发布；上面的公开下载仍指向 v1.0.1。开发版可通过 `python scripts/build.py` 生成本地 `dist/ai-review-1.1.0.ankiaddon`，具体功能和界面以最终验收为准。

复习面板支持 AI 出题、追问和知识点讲解。用户可选择学习方式和各功能提示词；AI 建议不代替 Anki 原生评分，提示后的回答应与首次独立回答区分。讲解可能在作答前揭示答案。

思考程度可按评分、出题、追问和讲解分别配置或继承默认值。只有显式启用并选择服务支持的档位才发送参数；服务明确拒绝时，可由用户选择允许移除参数后重试一次，成功回退应在界面提示。服务商对参数的支持不同，建议分别测试各功能。

在设置的「知识库」中创建知识库并导入 Markdown、TXT、DOCX 或带文本的 PDF。随后到「检索授权」启用 RAG，并选择要检索的 AI 功能；如使用远程 Embedding，需要单独同意将文档分块发送给 Embedding 服务。向聊天模型发送检索片段也需要单独同意，两项授权互不替代。原题评分默认不检索，可按功能单独启用；索引保存于本机，可从「检索授权」备份。向量检索不可用时会回退到关键词检索。PDF 需有可提取文本，扫描件不做 OCR。

## 标准卡字段映射

普通卡片默认尝试自动识别答案。如果背面包含多个非空字段，插件不能可靠判断哪个是必答内容时会提示无法识别。可在 AI Review 设置的“标准卡字段映射”中：

1. 选择笔记类型。
2. 选择一个“标准答案字段”，按需要勾选“辅助字段”。
3. 保存设置后重新进入卡片评估；可清除此类型映射以恢复自动识别。

映射按笔记类型生效，适用于普通卡片；原生 Cloze 仍按当前挖空识别。辅助字段会作为上下文发送给所配置的 AI 服务，请只选择适合发送的内容。

例如，卡片要求回答湖南简称和行政中心时，只回答简称可能会被提示遗漏；评分仍由用户最终决定。

## 隐私

主动评估会向配置的服务发送当前问题、考查目标、辅助上下文、回答及评分规则。密钥保存在本地插件配置中；模型自报置信度并非经过校准的准确率。详见[隐私说明](docs/PRIVACY.md)。

## 开发与验证

使用 Python 3.13 运行 `python scripts/setup_dev.py`，再运行 `.venv/Scripts/python -m pytest`（Windows）或 `.venv/bin/python -m pytest`（macOS/Linux）。Node.js 仅为开发时面板自动测试所需，使用插件不需要单独安装。`python scripts/build.py` 生成安装包；`scripts/install_dev.py` 只应指向独立测试插件目录，且拒绝覆盖。详见[测试报告](docs/TESTING.md)。

## 反馈与许可

欢迎通过 [GitHub Issues](https://github.com/wangruobing-dev/anki-ai-review/issues) 报告问题或提出建议。本项目采用 [AGPL-3.0-or-later](LICENSE) 许可证。
