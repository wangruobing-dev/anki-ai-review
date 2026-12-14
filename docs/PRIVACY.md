# Privacy / 隐私说明

- AI Review does not need a separate AI Review account. An API request is made when the user requests evaluation or a connection test.
- Evaluation sends the current question, identified answer targets, available contextual text, the submitted answer, grading instructions, and language/strictness settings to the configured service. The connection test sends a short test message. Review service terms and avoid submitting sensitive material unless appropriate.
- The service may process, retain, or charge for requests according to its own policies. AI confidence is self-reported.
- API keys are stored locally in Anki add-on configuration, not protected by a dedicated secret vault. Protect backups and access to that directory. The key is sent in the authorization header to the configured endpoint; HTTPS is recommended.
- No default telemetry is intentionally implemented. Requests preserve TLS verification and do not follow redirects.
- Do not include personal configuration, logs, cards, keys or user files in a release. Review the archive before distribution.

主动评估会向所配置的服务发送当前问题、识别出的考查目标、辅助上下文、回答和评分规则；测试连接会发送简短测试消息。密钥保存在本地插件配置中，并非专用密钥保险库。服务方如何保存数据和计费以其政策为准。请避免发送不适合交给该服务的敏感内容。
