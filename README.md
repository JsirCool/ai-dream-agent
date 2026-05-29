# AI Dream Agent V1.3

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

## V1.3 本地种子数据

```powershell
python scripts\migrate.py
python scripts\seed_v13.py
python -m unittest discover -s tests -p test_v13_life_tree_rag.py -v
cd frontend
npm.cmd run lint
npm.cmd run build
```

V1.3 默认使用 SQLite 元数据和本地关键词召回，已经支持人生树、分支干预、节点记忆作用域、知识包绑定和聊天 trace 证据。后续配置 Qdrant 时，向量召回会作为适配层接入；未配置时继续使用本地关键词降级。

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

## V1.3 行为说明

- 配置 -> 知识库管理 -> 人生树：中间是可拖动画布，鼠标右键拖动画布，左键选择节点，左键拖动节点位置，滚轮缩放。
- 只有主分支可以训练；并且只有主分支最终的工作节点会被标记为当前训练人设。
- 非主分支可以对话和模拟未来，但不能训练。节点聊天记忆只保留在同一个节点内，不会串到其他时期或其他分支。
- 知识包不再由普通用户手动绑定。人生事件满足已发布知识包的解锁条件后，会自动解锁对应知识。
- 知识掌握度由 AI 根据阶段小传、事件、干预和技能变化评估；测试和内部脚本可以使用 deterministic fallback。
- 医学、法律等高风险知识包发布前必须定义允许范围和禁止范围。
- 配置 Qdrant 后会作为生产向量检索路径；未配置或无 embedding 时继续使用 keyword fallback。
- 修改阶段小传或事件属于破坏性人生事实编辑，会覆盖当前节点内容并清空本分支后续未来；界面提供先 fork 保留当前未来的选项。
