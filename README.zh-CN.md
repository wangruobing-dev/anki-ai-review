# AI Review for Anki

AI Review 是 Anki 桌面插件，可根据用户输入的答案给出 AI 评分建议；最终评分仍由用户使用 Anki 原生按钮选择。

## 功能特点

- 根据语义评估答案并建议 Anki 评分，最终由用户选择。
- 识别受支持普通卡和 Cloze 卡的当前考查目标，包括同编号多个挖空。
- 支持标准卡字段映射、自定义评分提示词，以及独立设置界面和 AI 回复语言。
- 支持 OpenAI 兼容服务和连接测试，包括 DeepSeek。

## 安装与设置

目标环境为 Anki 26.8.1（Python 3.13、Qt 6.11）。Windows 已完成隔离 GUI 验证；macOS、Linux 尚需实机验证，移动端不在支持范围。

1. 下载 [AI Review v1.0.1](https://github.com/wangruobing-dev/anki-ai-review/releases/download/v1.0.1/ai-review-1.0.1.ankiaddon)，用 Anki 打开安装包后重启 Anki。
2. 在工具菜单打开 AI Review 设置，填写兼容 Chat Completions 的地址、模型和所需密钥，保存并测试连接。例如 DeepSeek 可使用 `https://api.deepseek.com` 和模型 `deepseek-flash`；OpenAI 地址可使用 `https://api.openai.com/v1`。
3. 复习支持的卡片时输入答案，点击评估或按默认快捷键 `Ctrl+Enter`。查看建议后，使用 Anki 原生按钮评分。不支持的卡片仍可正常复习。

服务商字段是标签，地址和模型决定实际服务；接口参数支持情况因服务而异。界面语言与 AI 回复语言分别设置。界面语言选择“自动”时跟随 Anki。设置中可恢复默认评分提示词，“关于”页提供本地帮助。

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
