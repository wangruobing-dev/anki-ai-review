# AI Review settings

AI Review stores these options in Anki's local add-on configuration. Grading and speech use separate credentials. Each key is sent only to its corresponding service.

- `enabled`: show and enable the review panel.
- `language`: `auto`, `zh-CN`, or `en-US` for the interface. `auto` follows Anki's current language.
- `reply_language`: language requested for the AI's explanation.
- `expanded`: initial panel state.
- `enter_flip` (default off) submits and reveals on Enter in the answer box.
- `auto_rate` (default off) accepts Enter or a review button click on the front, reveals the answer when a valid rating arrives if needed, and records it through Anki after the countdown. Click the countdown or press Esc to cancel.
- `rating_delays` maps rating keys "1" through "4" to 0–60 seconds. Zero submits immediately, without a cancellation countdown. Missing entries inherit the previous `rate_delay` (default 3 seconds).
- `shortcut`: submit shortcut (`Ctrl+Enter`).
- `voice_enabled` (default off) enables Qwen realtime transcription. Set `voice_api_key` to a DashScope key matching `voice_region` (Beijing or Singapore). Choose `voice_language` (zh, en, yue, ja, ko).
- Hold the lower-left microphone button or `voice_shortcut` (default F2) to stream the default microphone to Alibaba Cloud. Audio is sent while held, even if cancelled later. The add-on does not save audio. Charges may apply.
- Release to replace the current answer with the final transcript. `voice_submit` (default on) sends it for grading using the existing reveal and rating settings. Turn this off to edit first. Esc cancels during recording or transcription. Reaching 60 seconds cancels the turn.
- `panel_mode`: `floating` (default) shows the panel as a draggable, resizable overlay; `bottom` keeps the legacy in-flow panel at the end of the card.
- `panel_layout`: floating window geometry `x`, `y`, `width`, `height` in pixels and `opacity` (0.2–1). Dragging the header or the resize corner updates these values automatically.
- `provider`, `base_url`, `api_key`, `model`: service label and OpenAI-compatible endpoint settings; the provider label does not select a different protocol.
- `temperature`, `max_tokens`, `timeout`: request limits.
- `prompt`: optional custom grading instructions. Empty uses `prompts/grading.txt`.
- `strictness`: `normal`, `strict`, or `lenient`.
- `show_explanation`, `show_missing`: control which explanation fields are shown.
- `debug`: enable in-memory diagnostic event logging. The Advanced settings can display and clear these events; they are not persisted across Anki restarts.
- `field_mappings`: optional standard-note-type answer/context field overrides. Each key is a note type name and each value has one `answer` field name plus a list of `context` field names. An empty object uses automatic answer detection. Cloze note types are excluded and their native cloze targets take priority.
- `reasoning`: optional reasoning settings. Disabled by default. When enabled, declare the levels supported by the chosen service, then choose a global level and optional per-feature overrides. `default` omits the API field; `inherit` uses the global level. `mapping` maps plugin levels to provider-specific string values. The connection test currently checks the grading setting only; support varies by provider and model.
