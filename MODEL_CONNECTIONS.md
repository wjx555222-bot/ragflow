# 用户模型连接

## 使用方式

1. 登录后打开侧栏的「模型连接」。
2. 可先选「服务商快捷填写」自动填入 API 根地址与示例模型，或自行选择接口类型并填写连接名称、服务商名称、API 根地址、模型 ID 和对应 API 密钥，保存。
3. 点击「测试连接」。此操作会向保存的服务地址发送一条简短聊天请求，可能产生少量费用。
4. 可以编辑连接并读取服务商模型列表；服务商不提供列表时，手动填写模型 ID 即可。
5. 同一服务商可以添加多条连接，分别保存不同账号或用途的密钥；可选择一条作为个人默认。

编辑时保持同一接口类型及API 根地址，密钥留空会保留原值；切换接口类型或API 根地址时必须填写新密钥，防止把旧服务商密钥发给新服务商。列表只显示固定掩码，不提供读取原密钥的接口。

连接测试会分别提示密钥失效、模型权限、模型或 API 路径、额度/限流、请求参数、超时及网络问题。提示不包含服务商返回的原始错误正文。真实服务商的文本流式响应和 AgentFlow 工具能力可按共同父目录的 [真实模型连接验收](../真实模型连接验收.md) 检查。

## 在任务中选择

| 项目 | 选择位置 | 保存方式 |
| --- | --- | --- |
| PipeFlow | 工作流编辑器 → LLM 节点配置 → 模型连接 | 保存节点配置，再保存工作流 |
| AgentFlow | 智能体详情 → 右侧模型连接 | 选择后自动保存，对该智能体的后续聊天生效 |
| RagFlow | 知识库对话区域或独立聊天页面 → 模型连接 | 选择后自动保存到当前对话 |

优先级：任务明确选择的连接 → 个人默认连接 → 原有服务端系统配置。选择连接时使用该连接保存的模型 ID。正在执行的请求使用开始时读取的配置；修改影响后续请求。

PipeFlow 编辑器点顶部「运行」会打开输入框；填写要处理的文字并点「开始运行」。输入会传给工作流的 Input 节点；右侧「执行日志」的「运行结果」显示 Output 节点的完整内容。固定任务也可留空运行。

停用或删除已选连接后，关联任务会明确报错，不会自动改用其他密钥。请在任务中重新选择，或清除个人默认。三个项目的账号、连接和选择分别存储，不会自动共享。

## 协议范围

接口类型决定请求协议与密钥发送方式；服务商名称仅作备注。

| 接口类型 | 默认 API 根地址 | 认证与用途 |
| --- | --- | --- |
| 通用兼容接口 | 按服务商文档填写，例如以 `/v1` 结尾 | Bearer API Key；使用 Chat Completions |
| Claude 原生 | `https://api.anthropic.com/v1` | Anthropic API Key；使用 Messages |
| Gemini 原生 | `https://generativelanguage.googleapis.com/v1beta` | Gemini API Key；使用 streamGenerateContent |

API 根地址应是服务商提供的 API 地址，不能填写网页登录地址或完整的调用路径。Claude 和 Gemini 的默认地址可直接使用；若选择第三方网关，须确认它实现了所选的**原生协议**。已有连接在升级后继续使用 OpenAI 兼容协议。Claude 和 Gemini 支持文本流式回答与客户端工具调用；AgentFlow 所选模型还需具备工具能力。连接测试只检查基础聊天，不能证明工具调用可用。当前未接入多模态输入、扩展思考、服务商内置工具，以及 Bedrock/Vertex 等云平台的特殊身份认证。RagFlow 此功能控制生成回答的模型，文档向量模型仍沿用原有配置。模型列表仅读取服务商返回的第一页（最多 500 项）；如未列出目标模型，可手动填写模型 ID。

### 服务商快捷填写

快捷填写会选择对应接口类型并填入下表的地址与示例模型；它不会申请密钥，也不会替你开通模型。所有字段保存前仍可修改。账号需要在对应服务商平台取得 API 密钥，ChatGPT 月度订阅不能代替这些密钥。

| 服务商 | 接口类型 | 预填 API 根地址 | 示例模型 |
| --- | --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-4.1-mini) | 通用兼容 | `https://api.openai.com/v1` | `gpt-4.1-mini` |
| [Claude / Anthropic](https://platform.claude.com/docs/en/models/sonnet-4-6/overview) | Claude 原生 | `https://api.anthropic.com/v1` | `claude-sonnet-4-6` |
| [Gemini / Google](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash) | Gemini 原生 | `https://generativelanguage.googleapis.com/v1beta` | `gemini-3.5-flash` |
| [DeepSeek](https://api-docs.deepseek.com/updates/) | 通用兼容 | `https://api.deepseek.com/v1` | `deepseek-v4-flash` |
| [阿里云百炼 / 通义千问](https://help.aliyun.com/zh/model-studio/model-calling-in-sub-workspace) | 通用兼容 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| [智谱 GLM](https://docs.bigmodel.cn/cn/guide/develop/openai/introduction) | 通用兼容 | `https://open.bigmodel.cn/api/paas/v4` | `glm-5.3-flash` |
| [Kimi / Moonshot](https://www.kimi.ai/help/kimi-api/api-overview) | 通用兼容 | `https://api.moonshot.ai/v1` | `kimi-k2.6` |

请以当前服务商文档、账号所在地域及已开通的模型为准调整地址和模型。这里的兼容接口支持标准文本聊天；特殊推理参数、视觉输入、厂商专有工具等能力须另行适配。由于没有真实服务商密钥，上述预设只能进行本地界面、配置与模拟请求验证，不能视作真实服务商联通验收。

协议依据：[Anthropic Messages 与认证](https://platform.claude.com/docs/en/api/overview)、[Gemini generateContent](https://ai.google.dev/api/generate-content)。

## 管理员配置与备份

后端按原方式安装 `requirements.txt` 并重启。首次启用连接功能时会创建 `model_connections` 和 `model_selections` 两张表。已有连接升级时，启动过程会先为现有 SQLite 数据库生成带 `before-connection-protocol` 标记的备份，再给连接表增加 `protocol` 列，旧记录默认 `openai`。升级前仍应自行备份数据库及服务配置；生产环境请检查备份文件并保留原加密配置。

在 `backend/.env` 中可配置：

```dotenv
# 建议在首次保存连接前设置为独立的随机值，至少 32 字符。
MODEL_CONNECTION_ENCRYPTION_KEY=
# 只有需要本地模型或受信任私有网关时才设置；逗号分隔完整来源，不带路径。
MODEL_CONNECTION_ALLOWED_ORIGINS=
```

`MODEL_CONNECTION_ENCRYPTION_KEY` 留空时，从现有强 `SECRET_KEY` 派生加密材料。加密使用 Fernet，派生包含项目名称。备份数据库时必须同时保留对应加密配置；切换独立加密材料、修改派生所用的 `SECRET_KEY`，或直接在项目间拷贝密文，都会导致旧密钥无法解密。当前没有批量换密迁移工具；需要保留原配置，或在新配置下逐条重新填写服务商密钥。

自定义公网连接只接受 HTTPS 默认端口，并检查 DNS 结果、固定实际连接 IP、保留证书校验与服务器名称，禁止跨来源请求和重定向，不继承系统代理。

本地服务需由管理员明确允许来源。例如本机服务监听 11434 时，可设置 `MODEL_CONNECTION_ALLOWED_ORIGINS=http://127.0.0.1:11434`，然后用户填写其 API 根地址。来源允许项信任该主机与端口，不限制路径；仅填写你管理且允许用户访问的模型服务。Docker 中地址以容器的网络视角解释。无认证本地兼容服务仍需填写一个非空占位密钥，例如 `local-model-key`，该值会作为 Bearer 凭据发送。

## API

所有接口位于 `/api/model-connections`，使用原有登录令牌鉴权：

- `GET /`、`POST /`：列出自己的连接、创建连接（实际路由无末尾斜杠）。
- `PUT /{id}`、`DELETE /{id}`：编辑、删除自己的连接。
- `POST /{id}/test`、`GET /{id}/models`：测试聊天、读取模型列表。
- `GET/PUT /selection/default/me`：个人默认，提交 `connection_id: null` 清除。
- AgentFlow：`GET/PUT /selection/agent/{agent_id}`。
- RagFlow：`GET/PUT /selection/conversation/{conversation_id}`。
- PipeFlow：在 LLM 节点的 `config.model_connection_id` 保存连接 ID。

创建或编辑字段：`name`、`provider`、`protocol`（`openai`、`anthropic` 或 `gemini`）、`base_url`、`model`、`api_key`、`is_active`。编辑时省略 `protocol` 保持原类型；改变类型或API 根地址必须同时提供新密钥。选择接口和执行入口均检查所属用户；其他用户的连接不可读、不可测试、不可使用。工作流中只保存连接 ID，不保存解密后的密钥。

