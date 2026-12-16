# Privacy / 隐私说明

- AI Review does not need a separate AI Review account. An API request is made when the user requests evaluation or a connection test.
- Grading and AI learning include original card image bytes, potentially including embedded metadata. 评估和 AI 学习会将卡片原图（可能含照片元数据）发送给所配置的服务。
- Evaluation sends the current question, identified answer targets, available contextual text, the submitted answer, grading instructions, and language/strictness settings to the configured service. The connection test sends a short test message. Review service terms and avoid submitting sensitive material unless appropriate.
- The service may process, retain, or charge for requests according to its own policies. AI confidence is self-reported.
- API keys are stored locally in Anki add-on configuration, not protected by a dedicated secret vault. Protect backups and access to that directory. The key is sent in the authorization header to the configured endpoint; HTTPS is recommended.
- No default telemetry is intentionally implemented. Requests preserve TLS verification and do not follow redirects.
- Do not include personal configuration, logs, cards, keys or user files in a release. Review the archive before distribution.

主动评估会向所配置的服务发送当前问题、识别出的考查目标、辅助上下文、回答和评分规则；测试连接会发送简短测试消息。密钥保存在本地插件配置中，并非专用密钥保险库。服务方如何保存数据和计费以其政策为准。请避免发送不适合交给该服务的敏感内容。

## v1.1.0 knowledge features / 1.1.0 知识库功能

These features are under development. Document import must be initiated by the user. Local indexes and imported material may contain sensitive information; protect the local add-on data directory and backups. Do not package indexes or user documents for distribution.

Remote embedding and chat context require **separate consent**. If remote embedding is enabled and consented to, document chunks are sent to the configured embedding endpoint. If chat-context sharing is separately enabled and consented to, relevant retrieved passages may be sent to the configured chat endpoint along with the current request. Consent to one does not authorize the other. Original-card grading does not retrieve knowledge by default; retrieval can be enabled per feature. Provider retention, processing and billing follow the respective service policies.

知识库功能仍在开发。资料应由用户主动选择导入，本地索引和备份可能包含敏感内容。远程 Embedding 上传文档分块与聊天请求发送检索片段需要**分别同意**；同意其中一项不等于同意另一项。原题评分默认不检索，可按功能单独启用。请根据各服务的处理、保留和计费政策选择是否授权。
