# 支付故障复盘知识库

运行 `backend` 目录下的 `python ../examples/install_incident_knowledge_base.py`，会为本地 `wwxw` 账户安装或修复“示例｜支付故障复盘知识库”，索引三份虚构资料，并执行一次真实向量检索。脚本可重复运行，不会重复添加同名文档。

在知识库的检索预览中提问：“为什么此次支付故障定为 P1？恢复检查和证据缺口是什么？”三份资料分别覆盖响应规则、时间线和待办/缺口，适合检查跨文档引用以及“未证实根因”的处理。模型问答另需可用的模型连接。

可选联动：`python ../examples/create_incident_demo_token.py <临时文件路径>` 会创建一个仅限该示例知识库的只读令牌，有效期 30 天。将临时文件路径传给 AgentFlow 的 `examples/connect_incident_rag.py`；连接测试成功后，后者会删除含明文令牌的临时文件。可在知识库文档页撤销令牌。
