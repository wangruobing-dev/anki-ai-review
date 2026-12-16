# Changelog

## 1.1.0 — 2026-12-16

- Added opt-in Qwen streaming voice input with push-to-talk, live transcription and cancellation.
- Added image-aware grading, free retelling, and optional automatic reveal and rating with separate delays for each rating.
- Improved Enhanced Cloze targeting, BMP handling and grading response parsing.

- Added a floating review panel as the default display mode, with draggable header, resizable corner and configurable position, size and opacity; the legacy card-bottom panel remains available as an option.
- Added AI-generated questions, follow-up questions, Markdown explanations and separate prompts for each activity.
- Added local knowledge libraries, document import, keyword and vector retrieval, verified reference IDs and independent upload permissions.
- Added opt-in reasoning effort per feature and explicit reporting when a service requires a retry with default reasoning.
- Added isolated Windows GUI tests and an upgrade check for the local knowledge index.

## 1.0.1

- Added semantic answer assessment and suggested Anki ratings for supported cards.
- Improved identification of current Cloze targets and standard-card answers; added per-note-type field mapping.
- Added configurable OpenAI-compatible providers, prompts, interface and reply languages, and a connection test.
- Improved DeepSeek Flash compatibility and distinguished balance, truncated and empty responses.
- Added isolated Windows GUI, local mock service and automated test coverage. macOS and Linux real-device testing remains pending.
