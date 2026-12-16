# AI Review for Anki

AI Review is a desktop add-on that suggests a rating for a written answer. By default the learner makes the final choice using Anki’s own buttons. See [中文说明](README.zh-CN.md).

## Features

- Semantic answer assessment with suggested Anki ratings; you choose the final rating.
- Current-target detection for supported standard and Cloze cards, including multiple blanks with the same number.
- Configurable field mappings, grading prompt, interface language and AI reply language.
- Floating review panel by default: drag the header to move, drag the corner to resize, and set exact position, size and opacity in settings; the legacy card-bottom panel remains an option.
- OpenAI-compatible services, including DeepSeek, and a connection test.

## Installation and setup

The target is Anki 26.8.1 (Python 3.13, Qt 6.11). An isolated Windows GUI flow has been verified; macOS and Linux still need real-device testing. Mobile apps are outside scope.

1. Download [AI Review v1.1.0](https://github.com/wangruobing-dev/anki-ai-review/releases/download/v1.1.0/ai-review-1.1.0.ankiaddon), open the file in Anki, and restart Anki.
2. Open AI Review settings from the Tools menu. Enter a Chat Completions-compatible endpoint, model and any required key, save, and test the connection. For example, DeepSeek uses `https://api.deepseek.com` and model `deepseek-flash`; the OpenAI base can be `https://api.openai.com/v1`.
3. Optionally enable Enter to submit and reveal (Shift+Enter inserts a newline) and automatic rating in General. Both default to off. With automatic rating enabled, Enter or the review button submits on the front. A valid suggestion reveals the answer if needed. The countdown waits for the answer and native rating buttons. Click the countdown or press Esc to cancel, or rate manually. Each rating has its own delay (0–60 seconds, default 3). Zero submits immediately without a cancellation countdown. Native auto-advance disables this automation.
4. On a supported review card, enter an answer and submit it using the button or default shortcut `Ctrl+Enter`. Review the suggestion, then choose an Anki rating. Unsupported cards remain available for normal review.

The provider field is a label; the endpoint and model select the service. Supported parameters vary by service. Interface and AI reply languages are separate; `auto` follows Anki’s interface language. The settings window includes a button to restore the default grading prompt and local help on the About tab.

## Voice input

Enable Voice input in settings and provide a DashScope API key for the selected region. Hold F2 or the lower-left microphone button to stream audio to Qwen. Release to submit the final transcript, or disable automatic submission to edit it first. Esc cancels the turn. Audio already sent cannot be recalled. Charges may apply.

## Learning features

The review panel offers AI-generated questions, follow-up questions and explanations, with separate learning modes and prompts. Use Anki’s native buttons to choose the rating. Follow-up responses and responses after a hint are recorded separately from the first independent answer. An explanation can reveal the answer before submission.

Reasoning effort can be configured per grading, question generation, follow-up and explanation, or inherited from the default. Parameters are sent only after explicit enablement and selection of supported levels. If a service explicitly rejects the parameter, an optional user-enabled retry may remove it once; a successful fallback must be disclosed. Test each feature against the chosen provider.

In **Knowledge Base**, create a library and import Markdown, TXT, DOCX or text-based PDFs. Then use **Retrieval permissions** to enable RAG and choose which AI features use it. Original-card grading starts with retrieval disabled. Sending chunks or search queries to a remote embedding service and sending retrieved passages to the chat service require separate permissions. Indexes stay on your computer and can be backed up. Keyword search is available if vector search fails. Scanned PDFs require a text layer.

## Image grading

Use a vision-capable chat model. Grading and AI learning send visible front and back images and mapped context images to the configured service. Local and inline PNG, JPEG, GIF, BMP and WebP are supported up to 20 MiB combined. Remote images are never fetched. Image-only answers are supported. Missing images or incomplete model observations block grading.

## Standard-card field mapping

The add-on attempts to detect answers automatically. When a card back contains multiple non-empty fields and the required answer is ambiguous, it reports that it cannot identify the target. In AI Review settings, open **Standard card field mapping**:

1. Select the note type.
2. Select one standard answer field and, optionally, supporting fields.
3. Save the settings and return to the card. Clear the mapping for that type to restore automatic detection.

Mappings apply to standard note types; native Cloze cards still use the current cloze target. Supporting fields are sent as context to the configured AI service, so select only content appropriate to share.

For example, if a card asks for Hunan’s abbreviation and capital, an answer that gives only the abbreviation can be identified as incomplete; the result is still a suggestion.

## Privacy

An evaluation sends the current question, identified targets, context, answer and grading instructions to the configured service. The key is saved in local add-on configuration. Model-reported confidence is not calibrated accuracy. See [privacy details](docs/PRIVACY.md).

## Development and verification

Use Python 3.13 and run `python scripts/setup_dev.py`, then `.venv/Scripts/python -m pytest` on Windows or `.venv/bin/python -m pytest` on macOS/Linux. Node.js is required only for development-time panel tests, not to use the add-on. `python scripts/build.py` produces the package; `scripts/install_dev.py` requires an isolated test add-ons directory and refuses to overwrite. See the [test report](docs/TESTING.md).

## Support and license

Report issues or request features through [GitHub Issues](https://github.com/wangruobing-dev/anki-ai-review/issues). AI Review is licensed under [AGPL-3.0-or-later](LICENSE).
