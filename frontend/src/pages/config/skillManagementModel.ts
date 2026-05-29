import { SkillCallLog, SkillCandidate } from '../../types';

export interface SystemSkillDefinition {
  key: string;
  name: string;
  status: '内置' | '规划中';
  category: string;
  description: string;
  triggerRule: string;
  content: string;
  isCustomized?: boolean;
  updatedAt?: string;
}

export interface SystemSkillDraft {
  content: string;
  updatedAt: string;
}

export interface CandidatePreviewModel {
  primaryTitle: string;
  primaryContent: string;
  collapsedHint: string;
  defaultExpanded: boolean;
  summaryItems: Array<{ label: string; text: string }>;
  evidenceItems: Array<{ label: string; text: string }>;
  callCount: number;
}

export const SYSTEM_SKILL_DRAFTS_STORAGE_KEY = 'app_system_skill_drafts';

export const SYSTEM_SKILL_DEFINITIONS: SystemSkillDefinition[] = [
  {
    key: 'ai_dream_generation_orchestrator',
    name: 'AI 生成总调度',
    status: '内置',
    category: '生成编排',
    description: '在任何模型生成前判断任务类型、检查上下文、选择专项 Skill，并约束节点、分支、知识和写入边界。',
    triggerRule: '人设生成、节点聊天、记忆整理、人生树模拟、知识包评估、RAG 证据组装、评测回流或 Skill 候选生成前触发。',
    content: `# AI Dream Generation Orchestrator

## 作用
作为 AI Dream Agent 的生成总入口。它不直接替代所有专项 Skill，而是在任何模型生成前完成任务分类、上下文检查、专项 Skill 选择、输出合同和写入策略判断。

## 任务分类
- persona_distillation：从资料、台词、评价中生成人设草稿。
- chat_reply：用户和当前人设聊天。
- node_chat_memory_condensation：整理某个节点下的长期聊天记忆。
- life_stage_simulation：生成下一阶段或一路生成到工作。
- life_event_expansion：把阶段小传拆成可展开事件列表。
- intervention_branch_simulation：用户在某节点干预后生成新分支。
- knowledge_pack_definition：定义知识包边界、来源和切块规则。
- knowledge_mastery_evaluation：根据经历判断知识包掌握度。
- scoped_rag_evidence_composition：为当前节点回答组装 RAG 证据。
- dream_skill_candidate_generator：从稳定行为模式生成 Skill 候选。

## 通用规则
- 先确定 version_id；涉及人生树时还必须确定 tree_id、branch_id、node_id。
- 用户入口只走已启用云端模型，本地 stub 只保留给测试和内部脚本。
- 没有人生树上下文时，聊天行为保持旧流程。
- 有人生树上下文时，才附加节点、分支、知识和 scoped memory。
- 当前节点不能读取未来节点知识。
- 当前节点聊天记忆不继承到其他节点。
- 非主分支可模拟和对话，但不能作为正式训练来源。
- 默认只生成候选、建议或补丁，用户确认前不写正式人设、长期记忆、人生事实或启用 Skill。

## 输出
每次生成前先形成 generation_plan，包含 task_type、selected_skill、required_context、missing_context、isolation_scope、write_policy、risk_flags 和 output_contract。
`,
  },
  {
    key: 'life_stage_simulation',
    name: '人生阶段模拟',
    status: '内置',
    category: '人生树',
    description: '根据当前节点小传、事件、干预原因和分支历史，生成下一阶段或一路生成到工作。',
    triggerRule: '用户在任意人生节点点击生成下一阶段或一键生成到工作时触发。',
    content: `# 人生阶段模拟

## 作用
根据当前人生树节点的阶段小传、事件列表、分支历史、干预原因、节点知识状态和长期影响，推演后续人生阶段。

## 输入
- 当前节点的小传和事件列表
- 当前分支已经发生的完整人生线
- 分支 fork 原因或干预内容
- 当前节点可见的知识、技能和记忆范围
- 用户在生成前填写的补充说明

## 规则
- 只能读取当前节点以及当前节点之前已经发生的内容。
- 不允许引用目标阶段之后的未来节点。
- 如果当前节点后已有未来节点，必须先提示覆盖风险，确认后才能清空并重新生成。
- 生成结果需要包含阶段小传、可展开事件列表、性格变化、关系变化、技能变化和知识掌握变化。

## 输出
- 下一阶段或后续多个阶段的人生节点
- 每个节点的阶段小传
- 每个节点的事件列表
- 后续知识包解锁判断所需的技能掌握信号
`,
  },
  {
    key: 'node_chat_memory_condensation',
    name: '节点聊天记忆整理',
    status: '内置',
    category: '记忆',
    description: '把同一人生节点内的聊天压缩成可持续记得的短记忆点，并确保不会污染其他节点或分支。',
    triggerRule: '同一 node_id 下发生多轮对话，且需要保存节点级长期记忆时触发。',
    content: `# 节点聊天记忆整理

## 作用
用户可以像时空旅行一样和不同时期的人设聊天。同一节点可以记得上次聊过什么，不同节点不能互相继承聊天记忆。

## 输入
- version_id
- tree_id
- branch_id
- node_id
- conversation_id
- 当前节点阶段、年龄、里程碑
- 最近对话消息
- 当前节点已有聊天记忆

## 规则
- 记忆写入目标必须是当前 node_id。
- 不写入全局长期记忆。
- 不写入主分支训练材料。
- 不把用户对 AI 的评价当成目标人设事实。
- 不把聊天内容自动变成人生事件，除非用户明确选择写入事件或干预。
- 高风险专业内容只记录“用户咨询过什么”，不要保存未经确认的专业结论。

## 输出
- memory_points：可写入当前节点的短记忆点。
- discarded：不适合保存的内容及原因。
- warnings：作用域、风险或证据不足提示。
`,
  },
  {
    key: 'life_node_chat_context',
    name: '节点对话上下文',
    status: '内置',
    category: '对话',
    description: '把对话限定到指定人生树节点，并保持同一节点记忆连续、不同节点互不污染。',
    triggerRule: '用户从人生画布某个节点点击对话时触发。',
    content: `# 节点对话上下文

## 作用
让用户像时空旅行一样，和某个分支、某个阶段的人设对话。

## 输入
- tree_id
- branch_id
- node_id
- 节点阶段、年龄、分支角色和阶段小传
- 当前节点可见的 scoped memory
- 当前节点允许召回的知识证据

## 规则
- 聊天页必须明确提示当前正在和哪个分支、哪个阶段的人设对话。
- 同一个节点复用同一条聊天记录。
- 不同节点之间的聊天记录、长期记忆和知识召回不能串读。
- 角色不需要记得用户在其他时期和他说过的话。
- 同一个节点内的聊天可以拥有连续记忆。

## 输出
- 带节点上下文的云端模型请求
- 节点级 conversation 绑定
- 节点级长期记忆边界
`,
  },
  {
    key: 'knowledge_mastery_evaluation',
    name: '知识掌握度评估',
    status: '内置',
    category: '知识库',
    description: '根据当前节点和祖先经历判断知识包掌握程度，输出内部掌握阶梯，用于控制 RAG 可见范围。',
    triggerRule: '人生节点生成或事件变更后，需要判断某个知识包是否自动解锁以及掌握到哪一档时触发。',
    content: `# 知识掌握度评估

## 作用
判断这个时期的人设到底掌握某个知识包到什么程度。掌握度由经历决定，不由用户界面手填，也不是绑定知识包就默认全会。

## 输入
- version_id
- tree_id
- branch_id
- node_id
- 当前节点阶段和年龄
- 当前节点和祖先节点可见事件
- 知识包 manifest
- 知识包边界和排除范围

## 掌握阶梯
- 25：接触过、听说过、短期尝试、兴趣弱或证据薄。
- 50：持续练习或学习过一段时间，能进行基础表达和基础判断。
- 75：长期系统学习，有作品、比赛、考试、项目或稳定实践证据。
- 100：专业训练或长期职业级实践，有强证据支持接近专家水平。

## 规则
- 只能输出 25、50、75、100。
- 只根据当前节点和祖先节点已经发生的经历判断。
- 不读取当前节点之后的未来事件。
- 学了但不喜欢、练习少、缺少成果时，掌握度可以低。
- 知识包只定义可用知识范围，不改写人生经历。
- 医学、法律、金融等高风险知识包即使掌握度高，也不能解除安全回答边界。

## 输出
- mastery_tier
- mastery_reason
- evidence_event_ids
- weak_evidence
- risk_notes
`,
  },
  {
    key: 'knowledge_pack_definition',
    name: '知识包定义',
    status: '内置',
    category: '知识库',
    description: '创建或发布知识包前，定义边界、来源、风险等级、适用阶段、切块规则和掌握阶梯。',
    triggerRule: '用户新建知识包、导入知识源、发布知识包或需要规范专业域边界时触发。',
    content: `# 知识包定义

## 作用
定义“某个人设在某个阶段可能掌握的知识范围”。知识包不是人生经历本身，也不会反向改写人生；它只规定可被解锁、检索和引用的知识边界。

## 输入
- version_id
- 知识包名称
- domain_key
- 知识包类型：基础包、阶段包、专业域包或干预包
- 目标使用场景
- 风险等级
- 包含范围
- 排除范围
- 来源说明

## 规则
- 先定义边界，再整理内容。
- 必须写清“包含什么”和“不包含什么”。
- 高风险领域必须标明回答限制，尤其是医学、法律、金融。
- 不要把知识包写成人生事件。
- 不要因为知识包存在就假设人设学过它。
- 来源可信度要标注，不能把低可信来源包装成权威事实。
- 知识包应该可拆成切块，每个切块都要有主题、适用阶段、来源和掌握度要求。

## 输出
- manifest
- chunking_rules
- publish_checks
- warnings
`,
  },
  {
    key: 'scoped_rag_evidence_composition',
    name: '节点 RAG 证据组装',
    status: '内置',
    category: '知识库',
    description: '回答前只组装当前节点可见、掌握度允许、不会未来泄漏的知识证据，并支持 Qdrant 不可用时关键词退化。',
    triggerRule: '用户在带人生树上下文的节点对话中提问，且当前节点存在可见知识包或需要知识证据时触发。',
    content: `# 节点 RAG 证据组装

## 作用
决定哪些知识证据可以进入当前节点的模型上下文。它不直接回答用户，只负责证据过滤和装配。

## 输入
- version_id
- tree_id
- branch_id
- node_id
- 当前节点年龄和阶段
- 用户问题
- 当前节点可见知识包绑定
- 每个绑定的 mastery_tier
- 候选知识切块

## 过滤规则
必须过滤掉：
- 不属于当前 version_id 的切块。
- 不属于当前 tree_id 的切块。
- 不属于当前分支可见范围的切块。
- available_from_age 大于当前年龄的切块。
- available_from_node_id 不在当前节点祖先链上的切块。
- required_mastery_tier 高于当前绑定掌握度的切块。
- 已禁用、未发布或来源不可信的切块。
- 会让过去节点知道未来经历或未来专业知识的切块。

## 召回策略
- 优先使用向量召回结果，但仍要经过全部作用域过滤。
- Qdrant 不可用、没有向量或向量召回为空时，可以使用关键词召回。
- 关键词召回结果必须标记 keyword 或 keyword_fallback。
- 低置信度结果可以进入候选，但要标记，不要伪装成强证据。

## 输出
- retrieval_mode
- evidence
- filtered_out
- warnings
- context_summary
`,
  },
  {
    key: 'knowledge_pack_unlock',
    name: '知识包自动解锁',
    status: '规划中',
    category: '知识库',
    description: '根据经历判断技能掌握程度，自动绑定对应知识包和掌握阶梯。',
    triggerRule: '人生节点生成完成后，根据事件和技能变化触发。',
    content: `# 知识包自动解锁

## 作用
让人设只有在经历中真正学习、练习或长期接触某个领域后，才自动获得对应知识包。

## 输入
- 节点事件列表
- 阶段小传
- 技能变化信号
- 知识包 manifest 中定义的边界、阶段和掌握阶梯

## 规则
- 不建议把知识包直接改写人生经历。
- 知识包只代表该节点能掌握、能召回的知识范围。
- 掌握程度由 AI 根据经历自动判断，可分为 25%、50%、75%、100%。
- 不同分支的掌握程度可以不同。
- 已发布知识包满足条件后自动解锁，不向普通用户展示内部百分比。

## 输出
- 节点知识包绑定
- 掌握阶梯
- 可用于 RAG 检索的边界范围
`,
  },
  {
    key: 'life_event_expansion',
    name: '经历事件展开',
    status: '内置',
    category: '人生树',
    description: '把阶段小传拆成可展开、可编辑、可追溯的具体事件列表，并标明长期影响。',
    triggerRule: '人生节点生成、用户编辑阶段小传或需要补足具体经历事件时触发。',
    content: `# 经历事件展开

## 作用
把“阶段小传”变成可查看、可编辑、可用于未来模拟的事件列表。阶段小传说明这个时期的大方向，事件列表说明这个时期具体发生了什么。

## 输入
- version_id
- tree_id
- branch_id
- node_id
- 当前节点年龄、阶段和里程碑
- 阶段小传
- 已有事件
- 当前分支祖先事件摘要
- 干预来源或用户编辑说明

## 规则
- 每条事件都要具体，不能只写抽象性格标签。
- 事件要解释“为什么人设会变成这样”，而不是只给结果。
- 事件要包含人物、场景、原因、过程、结果和长期影响。
- 事件必须符合当前年龄和阶段。
- 不要把未来节点才发生的事提前写进当前节点。
- 不要把知识包内容伪造成经历。
- 新增、编辑或删除人生事件属于人生事实修改，会清空当前分支中该节点之后的未来节点，等待重新模拟。
- 如果用户想保留旧版本，应先 fork 分支，再编辑当前节点。

## 输出
- stage_summary
- events
- impact
- knowledge_unlock_signals
- requires_future_resimulation
`,
  },
  {
    key: 'intervention_branch_simulation',
    name: '干预分支模拟',
    status: '内置',
    category: '人生树',
    description: '用户在某个人生节点施加干预后，先生成干预节点，再作为非训练分支继续模拟未来。',
    triggerRule: '用户在画布节点创建干预，例如学习音乐、停止训练、转专业或改变环境时触发。',
    content: `# 干预分支模拟

## 作用
处理用户在某个时期的人设身上施加干预。先生成干预节点，再由用户选择生成下一阶段或一键生成到工作。

## 输入
- version_id
- tree_id
- source_branch_id
- fork_node_id
- 干预说明
- fork 节点阶段、年龄、小传和事件
- fork 节点之前的祖先事件

## 规则
- 新分支必须从 fork_node_id fork。
- 新分支继承 fork 点及之前的全部历史。
- fork 点之后的未来只属于新分支，不影响源分支。
- 干预节点仍属于当前时期，不要直接跳到后续阶段。
- 生成干预节点后，后续阶段需要用户点击生成下一阶段或一键生成到工作。
- 非主分支只能用于模拟、对话和比较，不能作为正式训练来源。
- 干预可能带来正面、负面或混合影响，不要保证一定成功。

## 输出
- branch
- intervention_node
- events
- state_delta
- next_actions
- warnings
`,
  },
  {
    key: 'dream_memory_refinement',
    name: '做梦记忆提炼',
    status: '内置',
    category: '做梦',
    description: '从对话和梦境中提取稳定画像变化，沉淀为可复用的人设行为能力。',
    triggerRule: '做梦流程从对话记录中发现稳定行为变化或可复用能力时触发。',
    content: `# 做梦记忆提炼

## 作用
从对话记录和梦境整理结果中，提取稳定的人设变化、记忆点和候选 skill。

## 输入
- 最近对话记录
- 梦境整理 patch
- 用户确认或跳过的修改
- 已存在的人设画像和记忆

## 规则
- 只沉淀长期稳定、之后会反复用到的信息。
- 临时情绪、单次玩笑、无证据的猜测不写入长期记忆。
- 可复用行为能力应该进入 skill 候选，而不是混进普通记忆。

## 输出
- 记忆候选
- 人设变更候选
- skill 候选
`,
  },
];

export const mergeSystemSkillDrafts = (
  definitions: SystemSkillDefinition[],
  drafts: Record<string, SystemSkillDraft>,
): SystemSkillDefinition[] => (
  definitions.map((definition) => {
    const draft = drafts[definition.key];
    if (!draft?.content) return definition;
    return {
      ...definition,
      content: draft.content,
      updatedAt: draft.updatedAt,
      isCustomized: true,
    };
  })
);

export const buildSystemSkillSaveConfirmation = (skill: SystemSkillDefinition) => (
  `确认保存「${skill.name}」的系统 Skill 内容吗？保存后会覆盖当前本地编辑版本。`
);

export const buildCandidatePreviewModel = (
  candidate: SkillCandidate,
  logs: SkillCallLog[],
): CandidatePreviewModel => ({
  primaryTitle: 'SKILL.md',
  primaryContent: candidate.skill_md_content || '# SKILL.md\n\n当前候选还没有生成完整内容。',
  collapsedHint: '预览默认收起，展开查看完整内容。',
  defaultExpanded: false,
  callCount: logs.length,
  summaryItems: [
    { label: '触发条件', text: candidate.trigger_rule },
    { label: '测试方式', text: candidate.skill_test_plan || candidate.eval_cases.map((item) => item.title).join(' · ') || '暂无测试计划' },
    { label: '使用价值', text: candidate.usage || candidate.skill_purpose || candidate.description },
  ],
  evidenceItems: [
    {
      label: '来源',
      text: `${candidate.source_refs[0]?.reason || '来自做梦流程发现的稳定行为信号。'}\nPatch ${candidate.source_patch_id || '--'}`,
    },
    { label: '为什么新增', text: candidate.why_this_skill || candidate.review_note || candidate.description },
    { label: '禁止行为', text: candidate.forbidden_behaviors.join('\n') || '未记录' },
    { label: '参考关系', text: candidate.source_relationships?.join(' · ') || '未记录' },
  ],
});
