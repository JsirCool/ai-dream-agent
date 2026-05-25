# AI Dream Agent Development Guide

本项目可以只读参考 `../AI_dream项目技能包/ccb-source` 和 `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack`，但 CCB 不是本项目主框架，也不是可复制的生产代码。

开发前优先阅读：

- `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack/README.md`
- `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack/01_global_rules.md`
- `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack/02_module_priority.md`
- `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack/06_source_map_by_route.md`
- `../AI_dream项目技能包/ccb_md_index_pack/ccb-md-index-pack/07_target_project_mapping.md`

V1.0 只实现基础人设智能体、测试控制台、Prompt / Memory / Trace / Observation Log 和 V1.0 快照。真实微信、Dream Worker、Dream Patch、Skill Candidate 自动启用、大规模 RAG、多 Subagent、数字人都不属于 V1.0。

禁止：

- 大段复制 CCB 源码。
- 把 CCB CLI / TUI / Bash / File Tools 搬进产品 runtime。
- 写死真实 API Key、token、用户或生产配置。
- 伪造数据库写入成功或模型调用成功。
- 在生产环境默认启用 stub。
- 跳过 `trace_id`、`model_trace`、`observation_log`。

所有 LLM stub 必须隔离在 `backend/aidream/model_client.py`，并通过 `USE_LLM_STUB=true` 显式启用。`APP_ENV=production` 时不得启用 stub。
