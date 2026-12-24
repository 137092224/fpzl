"""AI 识别：通道密钥加密（crypto）、OpenAI 兼容客户端（client）、票面抽取（extract）。

通道配置存 ai_model_configs 表，密钥 AES-256-GCM 加密入库，主密钥只放环境变量
AI_MASTER_KEY（见 app/core/config.py 和 backend/.env.example）。第一版只接一家
OpenAI 兼容协议的服务商，后台可配多个通道、指定一个主通道。
"""
