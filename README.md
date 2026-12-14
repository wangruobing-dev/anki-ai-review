# AI Review for Anki

AI Review is a desktop add-on that suggests a rating for a written answer. The learner makes the final choice using Anki’s own buttons. See [中文说明](README.zh-CN.md).

## Features

- Semantic answer assessment with suggested Anki ratings; you choose the final rating.
- Current-target detection for supported standard and Cloze cards, including multiple blanks with the same number.
- Configurable field mappings, grading prompt, interface language and AI reply language.
- OpenAI-compatible services, including DeepSeek, and a connection test.

## Installation and setup

The target is Anki 26.8.1 (Python 3.13, Qt 6.11). An isolated Windows GUI flow has been verified; macOS and Linux still need real-device testing. Mobile apps are outside scope.

1. Download [AI Review v1.0.1](https://github.com/wangruobing-dev/anki-ai-review/releases/download/v1.0.1/ai-review-1.0.1.ankiaddon), open the file in Anki, and restart Anki.
2. Open AI Review settings from the Tools menu. Enter a Chat Completions-compatible endpoint, model and any required key, save, and test the connection. For example, DeepSeek uses `https://api.deepseek.com` and model `deepseek-flash`; the OpenAI base can be `https://api.openai.com/v1`.
3. On a supported review card, enter an answer and submit it using the button or default shortcut `Ctrl+Enter`. Review the suggestion, then choose an Anki rating. Unsupported cards remain available for normal review.

The provider field is a label; the endpoint and model select the service. Supported parameters vary by service. Interface and AI reply languages are separate; `auto` follows Anki’s interface language. The settings window includes a button to restore the default grading prompt and local help on the About tab.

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
