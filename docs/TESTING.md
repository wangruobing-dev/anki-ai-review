# Testing

## v1.0.1

- **Automated tests:** 97 tests passed locally with Python 3.13 and Anki 26.8.1. Node.js is needed for development-time panel tests.
- **Card extraction:** standard cards and Cloze scenarios were checked in an isolated collection. Additional templates were reviewed; this does not establish compatibility with every custom template.
- **Windows GUI:** an isolated profile was used to check settings, standard-card mapping, mapping persistence across note-type switches, connection testing, local mock grading, `Ctrl+Enter`, native answer display and input reset on the next card.
- **Real DeepSeek test:** two synthetic requests verified a connection and a partially correct answer. Local mock requests and real provider tests are separate checks; no real-card content is required for this test.
- **Network errors:** local tests cover timeout, malformed JSON, explicit retry, insufficient balance, empty content and truncated output. Additional real GUI failure and concurrency scenarios remain to be tested.

macOS and Linux need real-device testing. Other Anki versions have not been verified. GUI language switching, a complete native review with the add-on disabled, and comprehensive pre-submission answer-leak checks also need further validation. Results from a single model prompt do not guarantee future model behavior.

Build with `python scripts/build.py`. The output is `dist/ai-review-1.0.1.ankiaddon`; rerun the relevant tests after changes. An isolated GUI smoke profile can require a first-run language selection. Node.js is not required for normal add-on use.
