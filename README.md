# AI Dream Agent V1.2

V1.2 在基础人设与 Dream Worker 之上加入“成长”闭环：做梦产生 Skill Candidate，经 Sandbox 对比和人工确认后启用，并在真实对话中记录调用证据。V1.0 仍保留为基础基线，V1.1 作为做梦阶段快照。

当前实现是一个零外部依赖的本地可运行版本：

- 后端：Python 标准库 HTTP server
- 数据库：SQLite 真实持久化
- 前端：React / Vite
- 测试：Python `unittest`

后续可以把持久化层替换为 PostgreSQL / pgvector，把 HTTP 层替换为 FastAPI，但 V1.0 的数据边界、API、Trace 和防假实现规则已经落地。

## 快速开始

```powershell
cd D:\AI_dream\ai-dream-agent
python scripts\migrate.py
python scripts\seed_v1.py
python scripts\upgrade_v12.py
python scripts\run_dev.py
```

打开：

```text
http://127.0.0.1:8765
```

运行测试：

```powershell
python -m unittest discover -s tests
```

运行 API smoke：

```powershell
python scripts\smoke.py
```

## 环境变量

复制 `.env.example` 为 `.env` 后按需调整。默认本地开发使用 `USE_LLM_STUB=true`，不会伪造生产模型调用；响应和 trace 会明确标记 `is_stub=true`。

真实模型调用需要配置：

```text
USE_LLM_STUB=false
LLM_API_KEY=...
LLM_BASE_URL=https://api.openai.com/v1/chat/completions
LLM_MODEL=...
```

`APP_ENV=production` 时禁止 `USE_LLM_STUB=true`。

## V1.2 当前范围

- 真实微信接入
- 大规模 RAG / pgvector
- 完整 Knowledge Boundary
- 多 Subagent
- 数字人
- Bash / Shell / File Tools 进入产品 runtime

已实现：

- `做梦` 页从 Dream Patch 生成关系语气 Skill Candidate。
- `成长` 页展示来源、Sandbox 前后回答对比、人工启用和正式调用日志。
- 首个对话型 Skill 启用后会根据聊天对象关系进入回复上下文，并写入 Trace 证据。
