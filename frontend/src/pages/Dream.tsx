import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clock3,
  FileText,
  Layers3,
  Moon,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { api, postJson } from '../lib/api';
import type { DreamStep } from '../store/AppContext';
import { useAppContext } from '../store/AppContext';
import { CapabilityDreamHandoffResponse, DreamPatch, DreamRun, SourceLineageItem } from '../types';
import { ExplanationCard, SourceTrail, StateBadge } from '../components/FlowCards';
import { writeCapabilitySourceHandoff } from './config/capabilitySourceModel';

interface DreamObservation {
  observation_id: string;
  created_at: string;
  user_input: string;
  ai_response: string;
  relationship: string;
  processed_by_dream: boolean;
}

interface DreamConversationSource {
  conversation_id: string;
  title: string;
  preview: string;
  relationship: string;
  memory_capture_status: string;
  observation_count: number;
  processed_count: number;
  observations: DreamObservation[];
}

interface DreamSourcesResult {
  run_date: string;
  source_start_at: string;
  source_end_at: string;
  conversations: DreamConversationSource[];
  total_observations: number;
  processed_observations: number;
  default_selected_observation_ids: string[];
}

interface PatchItem {
  title?: string;
  topic?: string;
  name?: string;
  category?: string;
  content?: string;
  reason?: string;
  confidence?: number;
  usage?: string;
  application_scenarios?: string[];
  memory_point?: string;
  what_is_skill?: string;
  skill_purpose?: string;
  skill_test_plan?: string;
  why_it_matters?: string;
  why_this_skill?: string;
  next_action?: string;
  trigger_rule?: string;
  test_plan?: string;
  write_target?: string;
  review_status?: string;
  skill_key?: string;
  candidate_id?: string;
  source_signal_ids?: string[];
  [key: string]: unknown;
}

interface MemoryDisplayItem {
  title: string;
  point: string;
  usage?: string;
  sourceCount?: number;
}

interface SkillDisplayItem {
  title: string;
  what: string;
  applicationScenarios: string[];
  why: string;
  testPlan: string;
  triggerRule: string;
  sourceRelationships: string[];
  candidateId?: string;
}

interface ReviewPlanSection {
  title?: string;
  target?: string;
  action?: string;
  requires_review?: boolean;
  count?: number;
}

interface DreamReviewPlan {
  summary?: string;
  memory?: ReviewPlanSection;
  persona?: ReviewPlanSection;
  skill?: ReviewPlanSection;
  knowledge_gap?: ReviewPlanSection;
}

interface DreamTaskTraceItem {
  step_key?: string;
  step_label?: string;
  skill_key?: string;
  skill_name?: string;
  reason?: string;
  prompt_brief?: string;
  provider?: string;
  model?: string;
  latency_ms?: number;
  mode?: string;
  fallback_reason?: string;
}

interface ProcessLineageItem extends SourceLineageItem {
  mode?: string;
}

interface DreamOrganizationTrace {
  total_latency_ms?: number;
  task_lineage?: DreamTaskTraceItem[];
}

const steps: { key: DreamStep; title: string; subtitle: string }[] = [
  { key: 'orient', title: '读取', subtitle: '选对话源并开始处理' },
  { key: 'process', title: 'AI 整理', subtitle: '看候选记忆与 Skill' },
  { key: 'patch', title: '确认', subtitle: '人工核对写入目标' },
  { key: 'result', title: '结果', subtitle: '看本次变化与回滚状态' },
];

const processingChecklist = ['整理短记忆点', '判断人设修正', '判断是否需要新增 Skill'];

const statusLabel: Record<string, string> = {
  running: '处理中',
  generated: '待应用',
  ready: '待应用',
  applied: '已应用',
  skipped: '已跳过',
  failed: '失败',
  rolled_back: '已回滚',
};

const today = () => {
  const date = new Date();
  const month = `${date.getMonth() + 1}`.padStart(2, '0');
  const day = `${date.getDate()}`.padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
};

const formatDate = (value: string) => {
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'short' });
};

const formatTime = (value: string) => {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
};

const formatDurationMs = (value?: number) => {
  const ms = Number(value || 0);
  if (!Number.isFinite(ms) || ms <= 0) return '进行中';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const seconds = ms / 1000;
  return seconds >= 10 ? `${seconds.toFixed(0)}s` : `${seconds.toFixed(1)}s`;
};

const compact = (value = '', limit = 160) => {
  if (value.length <= limit) return value;
  return `${value.slice(0, limit)}...`;
};

const asItems = (value: unknown): PatchItem[] => (Array.isArray(value) ? value.filter((item) => item && typeof item === 'object') as PatchItem[] : []);
const asStrings = (value: unknown): string[] => (Array.isArray(value) ? value.map((item) => String(item || '')).filter(Boolean) : []);

const itemTitle = (item: PatchItem, fallback: string) => String(item.title || item.topic || item.name || fallback);
const rawDialoguePattern = /用户触发|AI回应|可保留的聊天印象|原文|\/\s*AI回应/;
const relationshipPattern = /(?:触发关系(?:有)?|比较明显的触发关系有)[：:]\s*([^。\n]+)/;

const cleanShortText = (value = '', limit = 88) => {
  const text = value.replace(/\s+/g, ' ').trim();
  if (text.length <= limit) return text;
  return `${text.slice(0, limit - 1).trim()}…`;
};

const relationshipFromText = (value = '') => {
  const match = value.match(relationshipPattern);
  return match?.[1]?.replace(/[。；;，,].*$/, '').trim() || '';
};

const memoryPointFromText = (value = '') => {
  const raw = value.trim();
  if (!raw) return '';

  const relationship = relationshipFromText(raw);
  if (rawDialoguePattern.test(raw)) {
    const userMatch = raw.match(/用户触发[：:]\s*([^/。\n]+)/);
    const aiMatch = raw.match(/AI回应[：:]\s*([^。\n]+)/);
    const userText = cleanShortText(userMatch?.[1] || '', 28);
    const aiText = cleanShortText(aiMatch?.[1] || '', 32);
    const parts = [
      relationship ? `${relationship}互动` : '',
      userText ? `用户说「${userText}」` : '',
      aiText ? `AI回应「${aiText}」` : '',
    ].filter(Boolean);
    return parts.length ? `${parts.join('，')}。` : '';
  }

  const withoutHeader = raw
    .replace(/^\d{4}-\d{2}-\d{2}\s*做梦整理[：:]\s*/, '')
    .replace(/\s*可保留的聊天印象[\s\S]*$/g, '')
    .replace(/\s*用户触发[\s\S]*$/g, '')
    .trim();
  return cleanShortText(withoutHeader);
};

const memoryDisplayTitle = (item: PatchItem, index: number) => {
  const category = String(item.category || '');
  if (category.includes('persona_interaction_pattern')) return '关系触发';
  if (category.includes('dream_signal_memory')) return itemTitle(item, `记忆点 ${index + 1}`);
  return itemTitle(item, `记忆点 ${index + 1}`)
    .replace(/^\d{4}-\d{2}-\d{2}\s*/, '')
    .replace('每日做梦整理', '关系场景');
};

const buildMemoryDisplayItems = (items: PatchItem[], briefItems: string[]): MemoryDisplayItem[] => {
  const seen = new Set<string>();
  const fromCandidates = items
    .map<MemoryDisplayItem | null>((item, index) => {
      const rawPoint = String(item.memory_point || item.content || item.reason || '').trim();
      const point = memoryPointFromText(rawPoint);
      if (!point || seen.has(point)) return null;
      seen.add(point);
      const usage = cleanShortText(String(item.usage || '').trim(), 72);
      return {
        title: memoryDisplayTitle(item, index),
        point,
        usage: usage || undefined,
        sourceCount: item.source_signal_ids?.length || 0,
      };
    })
    .filter((item): item is MemoryDisplayItem => Boolean(item));

  if (fromCandidates.length) return fromCandidates;

  return briefItems
    .map((item, index) => {
      const point = memoryPointFromText(item);
      if (!point || seen.has(point)) return null;
      seen.add(point);
      return { title: `记忆点 ${index + 1}`, point };
    })
    .filter((item): item is MemoryDisplayItem => Boolean(item));
};

const buildSkillDisplayItems = (items: PatchItem[]): SkillDisplayItem[] =>
  items
    .map<SkillDisplayItem | null>((item, index) => {
      const title = cleanShortText(itemTitle(item, `Skill ${index + 1}`), 28);
      const what = cleanShortText(String(item.what_is_skill || item.content || item.description || '').trim(), 120);
      const applicationScenarios = asStrings(item.application_scenarios)
        .map((scenario) => cleanShortText(scenario, 72))
        .filter(Boolean);
      const usageFallback = cleanShortText(String(item.usage || item.skill_purpose || '').trim(), 96);
      const why = cleanShortText(String(item.why_this_skill || item.reason || '').trim(), 120);
      const testPlan = cleanShortText(String(item.skill_test_plan || item.test_plan || '').trim(), 120);
      const triggerRule = cleanShortText(String(item.trigger_rule || '').trim(), 96);
      const sourceRelationships = asStrings(item.source_relationships)
        .map((relationship) => cleanShortText(relationship, 36))
        .filter(Boolean);
      if (!title && !what && !why) return null;
      return {
        title: title || `Skill ${index + 1}`,
        what: what || usageFallback,
        applicationScenarios: applicationScenarios.length ? applicationScenarios : (usageFallback ? [usageFallback] : []),
        why,
        testPlan,
        triggerRule,
        sourceRelationships,
        candidateId: item.candidate_id,
      };
    })
    .filter((item): item is SkillDisplayItem => Boolean(item));

const targetLabel = (value = '') => {
  if (value.includes('memory_item')) return '写入记忆库';
  if (value.includes('skill_candidate')) return '进入成长页 Sandbox';
  if (value.includes('persona_facets')) return '人设待确认';
  if (value.includes('knowledge')) return '知识缺口提示';
  return value || '待确认';
};

const reviewStatusLabel = (value = '') => {
  if (!value) return '待确认';
  if (value === 'pending') return '待确认';
  if (value === 'approved') return '已确认';
  if (value === 'rejected') return '已拒绝';
  return value;
};

const itemBody = (item: PatchItem) => {
  const parts: string[] = [];
  const memoryPoint = String(item.memory_point || '').trim();
  const skillHint = String(item.what_is_skill || '').trim();
  if (memoryPoint) parts.push(`记忆点：${memoryPoint}`);
  else if (item.content) parts.push(String(item.content));
  if (skillHint) parts.push(`是什么：${skillHint}`);
  if (item.skill_purpose) parts.push(`用途：${item.skill_purpose}`);
  else if (item.usage) parts.push(`用途：${item.usage}`);
  if (item.why_this_skill) parts.push(`为什么新增：${item.why_this_skill}`);
  if (item.why_it_matters) parts.push(`为什么重要：${item.why_it_matters}`);
  if (item.skill_test_plan) parts.push(`怎么测：${item.skill_test_plan}`);
  else if (item.test_plan) parts.push(`怎么测：${item.test_plan}`);
  if (item.trigger_rule) parts.push(`触发规则：${item.trigger_rule}`);
  if (item.next_action) parts.push(`下一步：${item.next_action}`);
  return parts.filter(Boolean).join('\n');
};

export const Dream: React.FC = () => {
  const navigate = useNavigate();
  const {
    config,
    dreamStep: step,
    setDreamStep: setStep,
    dreamRunDate: runDate,
    setDreamRunDate: setRunDate,
    dreamSelectedIds: selectedIds,
    setDreamSelectedIds: setSelectedIds,
    dreamExpandedConversationId: expandedConversationId,
    setDreamExpandedConversationId: setExpandedConversationId,
    dreamCuratorNote: curatorNote,
    setDreamCuratorNote: setCuratorNote,
    dreamActiveRun: activeRun,
    setDreamActiveRun: setActiveRun,
    dreamIsProcessing: isProcessing,
    setDreamIsProcessing: setIsProcessing,
    dreamMessage: message,
    setDreamMessage: setMessage,
    dreamError: error,
    setDreamError: setError,
    lifeSelection,
    setLifeSelection,
  } = useAppContext();
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const isMountedRef = useRef(true);
  const [sources, setSources] = useState<DreamSourcesResult | null>(null);
  const [isLoadingSources, setIsLoadingSources] = useState(false);
  const [isApplying, setIsApplying] = useState(false);
  const [isRollingBack, setIsRollingBack] = useState(false);
  const [capabilitySourceBusy, setCapabilitySourceBusy] = useState(false);

  const openSkillDistillation = (candidateId?: string) => {
    localStorage.setItem('app_config_tab', 'skills');
    navigate(`/config${candidateId ? `?candidate_id=${encodeURIComponent(candidateId)}` : ''}`);
  };

  useEffect(() => () => {
    isMountedRef.current = false;
  }, []);

  const patch: DreamPatch | null = activeRun?.patch || null;
  const patchData = patch?.patch || {};
  const reviewPlan = patchData.review_plan as DreamReviewPlan | undefined;
  const newMemoryCandidates = asItems(patchData.new_memory_candidates || patchData.memory_changes);
  const briefMemoryPoints = asStrings(patchData.brief_memory_points);
  const memoryDisplayItems = buildMemoryDisplayItems(newMemoryCandidates, briefMemoryPoints);
  const newSkillCandidates = asItems(patchData.new_skill_candidates);
  const skillDisplayItems = buildSkillDisplayItems(newSkillCandidates);
  const personaAdjustments = asItems(patchData.persona_adjustments);
  const needsPersonaAdjustment = Boolean(patchData.needs_persona_adjustment);
  const personaJudgeReason = String(patchData.persona_judge_reason || '');
  const needsNewSkill =
    typeof patchData.needs_new_skill === 'boolean' ? patchData.needs_new_skill : newSkillCandidates.length > 0;
  const skillJudgeReason = String(patchData.skill_judge_reason || '');
  const knowledgeGaps = asItems(patchData.knowledge_gaps);
  const dreamCapabilityTriggerText = useMemo(
    () => [
      reviewPlan?.summary,
      patch?.summary,
      activeRun?.summary?.headline,
      skillJudgeReason,
      ...newSkillCandidates.map((item) => [
        itemTitle(item, ''),
        item.what_is_skill,
        item.skill_purpose,
        item.why_this_skill,
      ].filter(Boolean).join(' / ')),
      ...knowledgeGaps.map((item) => [
        itemTitle(item, ''),
        item.content,
        item.why_it_matters,
      ].filter(Boolean).join(' / ')),
    ].filter(Boolean).join('\n'),
    [activeRun?.summary?.headline, knowledgeGaps, newSkillCandidates, patch?.summary, reviewPlan?.summary, skillJudgeReason],
  );
  const organization = (patchData.organization as DreamOrganizationTrace | undefined) || undefined;
  const taskLineage = Array.isArray(organization?.task_lineage) ? organization.task_lineage : [];
  const explanation = activeRun?.summary?.explanation;
  const explanationLineage = (explanation?.source_lineage || []) as SourceLineageItem[];
  const processLineage = taskLineage.map<ProcessLineageItem>((item, index) => {
    const title = item.step_label || item.skill_name || item.skill_key || `步骤 ${index + 1}`;
    const latency = formatDurationMs(item.latency_ms);
    const mode = item.mode ? ` · ${item.mode}` : '';
    const detailParts = [
      item.prompt_brief,
      item.reason ? `结果：${item.reason}` : '',
      item.fallback_reason ? `降级：${item.fallback_reason}` : '',
    ].filter(Boolean);
    return {
      label: title,
      value: `${latency}${mode}`,
      detail: detailParts.join('；'),
    };
  });
  const totalProcessLatency = formatDurationMs(organization?.total_latency_ms || taskLineage.reduce((sum, item) => sum + (Number(item.latency_ms) || 0), 0));
  const rollback = patchData.rollback as { can_rollback?: boolean; reason?: string } | undefined;
  const patchKeyStats = [
    {
      title: '写入记忆',
      value: `${reviewPlan?.memory?.count ?? newMemoryCandidates.length} 条`,
      badge: '长期记忆',
      detail: reviewPlan?.memory?.action || '只保留短记忆点，确认后写入长期记忆库。',
      tone: 'info' as const,
    },
    {
      title: 'Skill 处理',
      value: needsNewSkill ? '需要测试' : '不新增',
      badge: needsNewSkill ? '待验证' : '不新增',
      detail: skillJudgeReason || (needsNewSkill ? '这轮抽出了可复用的行为模式。' : '这轮没有出现新的可复用行为能力。'),
      tone: needsNewSkill ? 'warning' as const : 'neutral' as const,
    },
    {
      title: '人设修正',
      value: needsPersonaAdjustment ? '有建议' : '无需',
      badge: needsPersonaAdjustment ? '待确认' : '稳定',
      detail: personaJudgeReason || (needsPersonaAdjustment ? 'AI 已给出待确认修正。' : '这轮没有稳定的人设偏差。'),
      tone: needsPersonaAdjustment ? 'warning' as const : 'neutral' as const,
    },
    {
      title: 'Patch 状态',
      value: patch ? (statusLabel[patch.status] || patch.status) : '未生成',
      badge: rollback?.can_rollback ? '可回滚' : '暂不可回滚',
      detail: rollback?.can_rollback
        ? '已经应用的内容可以回滚。'
        : rollback?.reason || '还没应用，所以先不谈回滚。',
      tone: patch?.status === 'applied' ? ('success' as const) : ('neutral' as const),
    },
  ];
  const conversationList = useMemo(
    () => (sources && Array.isArray(sources.conversations) ? sources.conversations : []),
    [sources],
  );

  const selectedCount = selectedIds.length;
  const selectedConversationCount = useMemo(() => {
    if (!conversationList.length) return 0;
    return conversationList.filter((conversation) =>
      (Array.isArray(conversation.observations) ? conversation.observations : []).some((obs) =>
        selectedIds.includes(obs.observation_id),
      ),
    ).length;
  }, [conversationList, selectedIds]);

  useEffect(() => {
    scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
  }, [step]);

  const loadSources = async (
    date = runDate,
    options?: { resetSelection?: boolean; resetFeedback?: boolean },
  ) => {
    setIsLoadingSources(true);
    if (options?.resetFeedback) {
      setError('');
      setMessage('');
    }
    try {
      const data = await api<DreamSourcesResult>(`/api/dream/sources?run_date=${encodeURIComponent(date)}&include_processed=1`);
      if (!isMountedRef.current) return;
      setSources(data);
      const conversationIds = Array.isArray(data.conversations) ? data.conversations.map((conversation) => conversation.conversation_id) : [];
      const observationIds = new Set(
        (Array.isArray(data.conversations) ? data.conversations : []).flatMap((conversation) =>
          (Array.isArray(conversation.observations) ? conversation.observations : []).map((observation) => observation.observation_id),
        ),
      );
      setSelectedIds((current) => {
        if (options?.resetSelection) return data.default_selected_observation_ids || [];
        const preserved = current.filter((id) => observationIds.has(id));
        return preserved.length ? preserved : (data.default_selected_observation_ids || []);
      });
      setExpandedConversationId((current) => {
        if (options?.resetSelection) return conversationIds[0] || '';
        if (current && conversationIds.includes(current)) return current;
        return conversationIds[0] || '';
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取同步对话失败');
    } finally {
      if (isMountedRef.current) setIsLoadingSources(false);
    }
  };

  useEffect(() => {
    loadSources(runDate).catch(() => {});
  }, []);

  const changeDate = (nextDate: string) => {
    setRunDate(nextDate);
    setActiveRun(null);
    setIsProcessing(false);
    setStep('orient');
    setSelectedIds([]);
    setExpandedConversationId('');
    setCuratorNote('');
    setMessage('');
    setError('');
    loadSources(nextDate, { resetSelection: true, resetFeedback: true }).catch(() => {});
  };

  const toggleConversation = (conversation: DreamConversationSource) => {
    const ids = (Array.isArray(conversation.observations) ? conversation.observations : [])
      .filter((obs) => !obs.processed_by_dream)
      .map((obs) => obs.observation_id);
    if (!ids.length) return;
    const allSelected = ids.every((id) => selectedIds.includes(id));
    setSelectedIds((current) => {
      if (allSelected) return current.filter((id) => !ids.includes(id));
      return Array.from(new Set([...current, ...ids]));
    });
  };

  const toggleObservation = (observation: DreamObservation) => {
    if (observation.processed_by_dream) return;
    const observationId = observation.observation_id;
    setSelectedIds((current) =>
      current.includes(observationId)
        ? current.filter((id) => id !== observationId)
        : [...current, observationId],
    );
  };

  const createRun = async () => {
    if (selectedCount === 0) {
      setMessage('没有新增聊天记录，本次不需要重新处理。');
      return;
    }
    setIsProcessing(true);
    setError('');
    setMessage('');
    try {
      const run = await postJson<DreamRun>('/api/dream/runs', {
        run_date: runDate,
        trigger_type: 'manual',
        direction: 'guided_memory',
        include_processed: false,
        selected_observation_ids: selectedIds,
        curator_note: curatorNote,
      });
      setActiveRun(run);
      if (run.status === 'skipped' && !run.patch_id) {
        setSelectedIds([]);
        setMessage(run.summary?.headline || '没有新增聊天记录，本次不需要重新处理。');
        return;
      }
      setStep('orient');
      setMessage(run.summary?.headline || 'AI 整理已完成，可以切到第二步查看结果。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '做梦处理失败');
    } finally {
      setIsProcessing(false);
    }
  };

  const refreshRun = async () => {
    if (!activeRun) return;
    const run = await api<DreamRun>(`/api/dream/runs/${activeRun.run_id}`);
    setActiveRun(run);
  };

  useEffect(() => {
    if (activeRun?.run_id) {
      refreshRun().catch(() => {});
    }
  }, []);

  const applyRun = async () => {
    if (!activeRun || !activeRun.patch_id) return;
    setIsApplying(true);
    setError('');
    setMessage('');
    try {
      await postJson(`/api/dream/runs/${activeRun.run_id}/apply`, {});
      await refreshRun();
      setStep('result');
      setMessage('已经确认并写入长期记忆库；Skill 会按是否生成的结果继续留在成长页处理。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '应用失败');
    } finally {
      if (isMountedRef.current) setIsApplying(false);
    }
  };

  const rollbackPatch = async () => {
    if (!activeRun?.patch_id) return;
    setIsRollingBack(true);
    setError('');
    setMessage('');
    try {
      await postJson(`/api/dream-patches/${activeRun.patch_id}/rollback`, {});
      await refreshRun();
      setMessage('已经回滚这次写入的记忆。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '回滚失败');
    } finally {
      if (isMountedRef.current) setIsRollingBack(false);
    }
  };

  const exploreDreamCapabilitySources = async () => {
    if (!activeRun) return;
    setCapabilitySourceBusy(true);
    setError('');
    setMessage('');
    try {
      const triggerText = dreamCapabilityTriggerText || activeRun.summary?.headline || '梦境成长方向';
      const result = await postJson<CapabilityDreamHandoffResponse>('/api/capability/explorations/from-dream', {
        version_id: activeRun.version_id,
        tree_id: lifeSelection.treeId,
        branch_id: lifeSelection.branchId,
        node_id: lifeSelection.nodeId,
        branch_role: lifeSelection.branchRole,
        trigger_source: 'dream_run',
        trigger_ref: activeRun.patch_id || activeRun.run_id,
        trigger_text: triggerText,
      });
      setLifeSelection({
        treeId: result.target.tree_id,
        branchId: result.target.branch_id,
        nodeId: result.target.node_id,
        branchRole: result.target.branch_role,
      });
      writeCapabilitySourceHandoff(window.localStorage, {
        versionId: result.task.version_id,
        taskId: result.task.task_id,
        treeId: result.target.tree_id,
        branchId: result.target.branch_id,
        nodeId: result.target.node_id,
        branchRole: result.target.branch_role,
        triggerText: result.task.trigger_text,
      });
      setMessage(`已生成 ${result.candidates.length} 个能力源候选，正在打开成长页。`);
      navigate('/growth');
    } catch (err) {
      setError(err instanceof Error ? err.message : '能力源探索失败');
    } finally {
      if (isMountedRef.current) setCapabilitySourceBusy(false);
    }
  };

  const renderEmpty = (label = '无') => (
    <div className="rounded-[16px] bg-[#FAFAFC] border border-dashed border-black/[0.08] px-4 py-5 text-center text-[13px] font-medium text-gray-400">
      {label}
    </div>
  );

  const renderItemList = (items: PatchItem[], emptyLabel: string, showSkillAction = false) => {
    if (!items.length) return renderEmpty(emptyLabel);
    return (
      <div className="space-y-2">
        {items.map((item, index) => (
          <div key={`${itemTitle(item, 'item')}-${index}`} className="rounded-[18px] bg-[#FAFAFC] border border-black/[0.05] p-4">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[13px] font-bold text-gray-900">{itemTitle(item, `候选 ${index + 1}`)}</div>
                <div className="mt-1 flex flex-wrap gap-2">
                  {item.write_target && (
                    <StateBadge
                      label={targetLabel(item.write_target)}
                      tone={String(item.write_target).includes('skill_candidate') ? 'warning' : 'info'}
                    />
                  )}
                  {item.review_status && <StateBadge label={reviewStatusLabel(item.review_status)} tone="neutral" />}
                  {item.source_signal_ids?.length ? (
                    <StateBadge label={`来源 ${item.source_signal_ids.length} 条`} tone="neutral" />
                  ) : null}
                </div>
              </div>
            </div>
            <p className="mt-2 whitespace-pre-line text-[12px] leading-relaxed text-gray-500">{itemBody(item)}</p>
            {showSkillAction && item.candidate_id && (
              <button
                onClick={() => openSkillDistillation(String(item.candidate_id))}
                className="mt-3 inline-flex items-center gap-1.5 rounded-[10px] bg-emerald-50 px-3 py-2 text-[12px] font-bold text-emerald-700 transition hover:bg-emerald-100"
              >
                去skill沉淀验证
                <ArrowRight size={13} />
              </button>
            )}
          </div>
        ))}
      </div>
    );
  };

  const renderMemoryPointList = (items: MemoryDisplayItem[], emptyLabel = '无') => {
    if (!items.length) return renderEmpty(emptyLabel);
    return (
      <div className="space-y-3">
        {items.map((item, index) => (
          <div
            key={`${item.title}-${item.point}-${index}`}
            className="relative overflow-hidden rounded-[18px] border border-blue-100/70 bg-gradient-to-br from-white via-[#F9FBFF] to-[#F5FFF9] p-4 shadow-[0_12px_34px_rgba(15,23,42,0.05)]"
          >
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[13px] bg-blue-50 text-[13px] font-black text-blue-600">
                {index + 1}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-[13px] font-bold text-gray-950">{item.title}</h3>
                  {item.sourceCount ? <StateBadge label={`${item.sourceCount} 条证据`} tone="neutral" /> : null}
                </div>
                <p className="mt-2 text-[14px] leading-relaxed text-gray-700">{item.point}</p>
                {item.usage && (
                  <div className="mt-3 flex items-start gap-2 rounded-[13px] bg-emerald-50 px-3 py-2 text-[12px] leading-relaxed text-emerald-800">
                    <CheckCircle2 size={14} className="mt-0.5 shrink-0" />
                    <span>{item.usage}</span>
                  </div>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    );
  };

  const renderSkillList = (items: SkillDisplayItem[], needsSkill: boolean, judgeReason: string) => {
    const judgeTone = needsSkill ? 'warning' : 'neutral';
    const judgeLabel = needsSkill ? '需要新增' : '未生成';
    const judgeCopy = needsSkill
      ? judgeReason || 'AI 判断这轮有可复用、可测试的行为模式，适合新增 Skill。'
      : judgeReason || 'AI 判断本次做梦没有生成 Skill。';
    if (!needsSkill) {
      return (
        <div className="rounded-[18px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
          <div className="text-[12px] font-semibold text-gray-400">AI 判断</div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <StateBadge label={judgeLabel} tone={judgeTone} />
            <span className="text-[13px] font-semibold text-gray-900">本次做梦没有生成 Skill。</span>
          </div>
          <p className="mt-2 text-[12px] leading-relaxed text-gray-500">{judgeCopy}</p>
        </div>
      );
    }

    const emptyCopy = 'AI 判断需要新增 Skill，但这次没有整理出可展示候选。';

    return (
      <div className="space-y-3">
        <div className="rounded-[18px] border border-black/[0.05] bg-[#FAFAFC] p-4">
          <div className="text-[12px] font-semibold text-gray-400">AI 判断</div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <StateBadge label={judgeLabel} tone={judgeTone} />
            <span className="text-[13px] font-semibold text-gray-900">这轮有可复用的行为模式，值得抽成 Skill。</span>
          </div>
          <p className="mt-2 text-[12px] leading-relaxed text-gray-500">{judgeCopy}</p>
        </div>

        {items.length ? (
          <div className="space-y-3">
            {items.map((item, index) => (
              <div
                key={`${item.title}-${index}`}
                className="rounded-[18px] border border-black/[0.05] bg-white p-4 shadow-[0_10px_30px_rgba(15,23,42,0.03)]"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-[13px] font-bold text-gray-950">{item.title}</div>
                    <div className="mt-1 flex flex-wrap gap-2">
                      {item.sourceRelationships.slice(0, 2).map((relationship) => (
                        <StateBadge key={relationship} label={relationship} tone="neutral" />
                      ))}
                      {item.triggerRule ? <StateBadge label="有触发规则" tone="info" /> : null}
                    </div>
                  </div>
                  {item.candidateId && (
                    <button
                      onClick={() => openSkillDistillation(String(item.candidateId))}
                      className="shrink-0 inline-flex items-center gap-1.5 rounded-[10px] bg-emerald-50 px-3 py-2 text-[12px] font-bold text-emerald-700 transition hover:bg-emerald-100"
                    >
                      去skill沉淀验证
                      <ArrowRight size={13} />
                    </button>
                  )}
                </div>

                <div className="mt-3 space-y-2 text-[12px] leading-relaxed text-gray-600">
                  <div>
                    <span className="font-semibold text-gray-900">是什么：</span>
                    {item.what || '未提供'}
                  </div>
                  <div>
                    <span className="font-semibold text-gray-900">应用场景：</span>
                    {item.applicationScenarios.length ? item.applicationScenarios.join('；') : '未提供'}
                  </div>
                  {item.why && (
                    <div>
                      <span className="font-semibold text-gray-900">为什么新增：</span>
                      {item.why}
                    </div>
                  )}
                  {item.testPlan && (
                    <div>
                      <span className="font-semibold text-gray-900">怎么测：</span>
                      {item.testPlan}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-[18px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
            {emptyCopy}
          </div>
        )}
      </div>
    );
  };

  const stepIndex = steps.findIndex((item) => item.key === step);

  return (
    <div ref={scrollContainerRef} className="flex-1 h-full overflow-y-auto overflow-x-hidden bg-[#FAFAFC] relative" aria-busy={isProcessing}>
      {isProcessing && (
        <div className="fixed bottom-5 right-5 z-40 group">
          <div className="inline-flex items-center gap-2 rounded-full border border-black/[0.08] bg-black px-4 py-2 text-[13px] font-bold text-white shadow-[0_16px_45px_rgba(15,23,42,0.22)]">
            <RefreshCw size={15} className="animate-spin" />
            AI 整理中
          </div>
          <div className="pointer-events-none absolute bottom-full right-0 mb-3 hidden w-[320px] rounded-[18px] border border-black/[0.08] bg-white p-4 text-left shadow-[0_20px_60px_rgba(15,23,42,0.15)] group-hover:block">
            <div className="text-[12px] font-semibold text-gray-400">当前运行到哪了</div>
            <div className="mt-1 text-[14px] font-bold text-black">正在压缩这次做梦内容</div>
            <p className="mt-2 text-[12px] leading-relaxed text-gray-500">
              悬停查看当前步骤。后台会顺序跑 3 次模型调用：短记忆点、人设修正、Skill 候选；慢主要是模型等待，不是数据量。
            </p>
            <div className="mt-3 space-y-2">
              {processingChecklist.map((item) => (
                <div key={item} className="flex items-center gap-2 rounded-[12px] bg-[#FAFAFC] px-3 py-2 text-[12px] text-gray-600">
                  <Clock3 size={13} className="text-blue-500" />
                  <span>{item}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <div className="pointer-events-none absolute right-[-80px] top-[-80px] w-[260px] h-[260px] rounded-full bg-pink-100/50 blur-3xl" />
      <div className="pointer-events-none absolute left-[18%] top-[-120px] w-[320px] h-[220px] rounded-full bg-blue-100/60 blur-3xl" />

      <div className="relative z-10 min-h-full p-5 lg:p-6 flex flex-col gap-4 pb-6">
        <header className="shrink-0 flex flex-col gap-4">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
            <div>
              <div className="inline-flex items-center gap-2 rounded-full border border-black/[0.06] bg-white/90 px-3 py-1.5 text-[12px] font-semibold text-gray-500 shadow-sm">
                <Moon size={14} className="text-blue-500" />
                Dream Worker · 每天 00:05 自动整理前一天
              </div>
              <h1 className="mt-3 text-[30px] leading-tight font-bold tracking-tight text-black">做梦工作台</h1>
              <p className="mt-2 max-w-[760px] text-[13px] leading-relaxed text-gray-500 font-medium">
                从同步对话里抽出记忆线索，先由 AI 整理成可读候选，再在 Dream Patch 里确认哪些写入记忆库、哪些只进成长页测试。
              </p>
              <p className="mt-3 text-[12px] font-medium tracking-[0.04em] text-gray-400">
                主线：语料 → 人设 → 评测 → 做梦 → 成长 → 对话
              </p>
            </div>

            <div className="rounded-[16px] bg-white border border-black/[0.06] px-3.5 py-2.5 shadow-sm">
              <div className="text-[11px] font-semibold text-gray-400">当前模型</div>
              <div className="mt-1 text-[12px] font-bold text-gray-900">
                {config.configured ? `${config.activeProviderName || '已连接'} · ${config.modelName || '默认模型'}` : '未配置模型'}
              </div>
            </div>
          </div>

          <div className="rounded-[22px] border border-black/[0.06] bg-white/90 p-2.5 shadow-[0_10px_30px_rgba(15,23,42,0.04)]">
            <div className="flex flex-wrap items-stretch gap-1.5">
              {steps.map((item, index) => {
                const active = item.key === step;
                const done = index < stepIndex;
                return (
                  <button
                    key={item.key}
                    onClick={() => {
                      if (index <= stepIndex || activeRun) setStep(item.key);
                    }}
                    className={`min-w-[140px] flex-1 rounded-[15px] border px-3 py-2.5 text-left transition ${
                      active
                        ? 'border-black bg-black text-white'
                        : done
                          ? 'border-blue-100 bg-blue-50 text-blue-700'
                          : 'border-black/[0.06] bg-white text-gray-500 hover:border-black/[0.12]'
                    }`}
                  >
                    <div className="text-[11px] font-semibold uppercase tracking-[0.16em] opacity-70">
                      0{index + 1}
                    </div>
                    <div className="mt-1 text-[12px] font-bold">{item.title}</div>
                    <div className={`mt-0.5 text-[10px] leading-relaxed ${active ? 'text-white/70' : 'text-gray-400'}`}>
                      {item.subtitle}
                    </div>
                  </button>
                );
              })}
            </div>
            <div className="mt-2.5 h-1 rounded-full bg-gray-100">
              <div
                className="h-1 rounded-full bg-black transition-all"
                style={{ width: `${Math.min(100, ((stepIndex + 1) / steps.length) * 100)}%` }}
              />
            </div>
          </div>
        </header>

        {(message || error) && (
          <div className={`shrink-0 px-4 py-3 rounded-[16px] text-[13px] font-medium border ${
            error ? 'bg-red-50 text-red-700 border-red-100' : 'bg-white text-gray-600 border-black/[0.06]'
          }`}>
            {error || message}
          </div>
        )}


        {step === 'orient' && (
          <main className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_300px] gap-4">
            <section className="rounded-[24px] bg-white border border-black/[0.06] shadow-[0_10px_30px_rgba(15,23,42,0.04)] p-4 min-h-[540px]">
              <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
                <div>
                  <div className="text-[12px] font-semibold text-blue-500">第一步</div>
                  <h2 className="mt-1 text-[19px] font-bold text-black">定向读取</h2>
                  <p className="mt-1 text-[12px] leading-relaxed text-gray-500">选择哪一天的同步对话进入本次做梦，默认读取今天。</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="date"
                    value={runDate}
                    onChange={(event) => changeDate(event.target.value)}
                    className="h-9 rounded-[13px] bg-[#FAFAFC] border border-black/[0.08] px-3 text-[12px] font-semibold outline-none focus:border-blue-300"
                  />
                  <button
                    onClick={() => loadSources(runDate, { resetFeedback: true }).catch(() => {})}
                    disabled={isLoadingSources}
                    className="inline-flex items-center gap-2 h-9 rounded-[13px] bg-black px-3.5 text-[12px] font-bold text-white disabled:opacity-50"
                  >
                    <RefreshCw size={14} className={isLoadingSources ? 'animate-spin' : ''} />
                    重新读取
                  </button>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-3 gap-2.5">
                {[
                  ['对话', `${conversationList.length}`],
                  ['同步片段', `${sources?.total_observations || 0}`],
                  ['已选片段', `${selectedCount}`],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-[16px] bg-[#FAFAFC] border border-black/[0.04] p-3">
                    <div className="text-[12px] font-semibold text-gray-400">{label}</div>
                    <div className="mt-1 text-[22px] font-bold text-black">{value}</div>
                  </div>
                ))}
              </div>

              <div className="mt-4 space-y-3">
                {isLoadingSources ? (
                  renderEmpty('正在读取同步对话...')
                ) : !conversationList.length ? (
                  renderEmpty('这一天没有开启同步上下文的对话')
                ) : (
                  conversationList.map((conversation) => {
                    const obsList = Array.isArray(conversation.observations) ? conversation.observations : [];
                    const obsIds = obsList.map((obs) => obs.observation_id);
                    const allSelected = obsIds.every((id) => selectedIds.includes(id));
                    const expanded = expandedConversationId === conversation.conversation_id;
                    return (
                      <div key={conversation.conversation_id} className="rounded-[18px] bg-[#FAFAFC] border border-black/[0.05] p-3.5">
                        <div className="flex items-start gap-3">
                          <button
                            onClick={() => toggleConversation(conversation)}
                            className={`mt-0.5 w-6 h-6 rounded-full flex items-center justify-center border ${
                              allSelected ? 'bg-black border-black text-white' : 'bg-white border-black/[0.12] text-transparent'
                            }`}
                          >
                            <CheckCircle2 size={14} />
                          </button>
                          <button className="min-w-0 flex-1 text-left" onClick={() => setExpandedConversationId(expanded ? '' : conversation.conversation_id)}>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-[13px] font-bold text-gray-900">{conversation.title}</span>
                              <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-gray-400">{conversation.relationship}</span>
                              {conversation.processed_count > 0 && (
                                <span className="rounded-full bg-pink-50 px-2 py-0.5 text-[10px] font-semibold text-pink-500">已整理过 {conversation.processed_count}</span>
                              )}
                            </div>
                            <p className="mt-1 text-[11px] leading-relaxed text-gray-500">{compact(conversation.preview, 100)}</p>
                          </button>
                          <div className="shrink-0 text-[11px] font-semibold text-gray-400">{conversation.observation_count} 段</div>
                        </div>

                        {expanded && (
                          <div className="mt-3 max-h-[220px] overflow-y-auto custom-scrollbar space-y-2 pr-1">
                            {obsList.map((obs) => (
                              <div key={obs.observation_id} className="rounded-[15px] bg-white border border-black/[0.04] p-2.5">
                                <div className="flex items-center justify-between gap-3">
                                  <label className="flex items-center gap-2 text-[11px] font-semibold text-gray-500">
                                    <input
                                      type="checkbox"
                                      checked={selectedIds.includes(obs.observation_id)} disabled={obs.processed_by_dream}
                                      onChange={() => toggleObservation(obs)}
                                    />
                                    参与本次做梦
                                  </label>
                                  <span className="text-[10px] text-gray-400">{formatTime(obs.created_at)}</span>
                                </div>
                                <div className="mt-2.5 space-y-1.5 text-[11px] leading-relaxed">
                                  <p className="rounded-[12px] bg-blue-50/60 p-2.5 text-gray-700">我：{obs.user_input || '无'}</p>
                                  <p className="rounded-[12px] bg-gray-50 p-2.5 text-gray-700">AI：{obs.ai_response || '无'}</p>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </section>

            <aside className="rounded-[24px] bg-white border border-black/[0.06] shadow-[0_10px_30px_rgba(15,23,42,0.04)] p-4 xl:sticky xl:top-6 xl:self-start">
              <div className="w-10 h-10 rounded-2xl bg-gradient-to-br from-blue-50 to-pink-50 flex items-center justify-center text-blue-500">
                <Search size={17} />
              </div>
              <h2 className="mt-3.5 text-[17px] font-bold text-black">人工提示（可选）</h2>
              <p className="mt-2 text-[11px] leading-relaxed text-gray-500">
                这里可以补一条提醒，但不用写规则草稿。你点下开始后，后台会直接调用 AI 整理，把新记忆候选、人设修正点和是否需要新增 Skill 先判断出来。
              </p>
              <textarea
                value={curatorNote}
                onChange={(event) => setCuratorNote(event.target.value)}
                placeholder="例如：重点看关系触发、短句口吻、认怂后调侃的节奏。"
                className="mt-3 h-[140px] w-full resize-none rounded-[16px] bg-[#FAFAFC] border border-black/[0.06] p-3.5 text-[12px] leading-relaxed outline-none focus:border-blue-300"
              />
              <div className="mt-3 rounded-[16px] bg-[#FAFAFC] border border-black/[0.04] p-3">
                <div className="text-[11px] font-semibold text-gray-400">本次输入</div>
                <div className="mt-1.5 text-[12px] font-bold text-gray-900">{formatDate(runDate)}</div>
                <p className="mt-1 text-[11px] text-gray-500">{selectedConversationCount} 条对话，{selectedCount} 个同步片段。</p>
                <p className="mt-1.5 text-[11px] text-gray-400">AI 整理会在点击后立即开始，不是本地规则草稿。</p>
              </div>
              <button
                onClick={createRun}
                disabled={isProcessing || selectedCount === 0}
                className="mt-3.5 w-full inline-flex items-center justify-center gap-2 rounded-[15px] bg-black px-4 py-2.5 text-[12px] font-bold text-white shadow-sm disabled:opacity-40"
              >
                {isProcessing ? <RefreshCw size={15} className="animate-spin" /> : <ArrowRight size={15} />}
                开始记忆处理
              </button>
            </aside>
          </main>
        )}

        {step === 'process' && (
          <main className="rounded-[26px] bg-white border border-black/[0.06] shadow-[0_10px_30px_rgba(15,23,42,0.04)] p-5">
            <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
              <div>
                <div className="text-[12px] font-semibold text-blue-500">第二步</div>
                <h2 className="mt-1 text-[20px] font-bold text-black">AI 整理结果</h2>
                <p className="mt-1 text-[13px] leading-relaxed text-gray-500">
                  你在第一步点击开始后，后台已经直接调用 AI，把新记忆候选整理成可读版本，并同步判断人设修正和是否需要新增 Skill。
                </p>
              </div>
            <div className="flex gap-2">
                <button onClick={() => setStep('orient')} className="inline-flex items-center gap-2 rounded-[14px] bg-[#FAFAFC] px-4 py-2.5 text-[13px] font-bold text-gray-600">
                  <ArrowLeft size={15} />
                  返回读取
                </button>
                <button onClick={() => setStep('patch')} disabled={!activeRun} className="inline-flex items-center gap-2 rounded-[14px] bg-black px-4 py-2.5 text-[13px] font-bold text-white disabled:opacity-40">
                  进入 Dream Patch
                  <ArrowRight size={15} />
                </button>
              </div>
            </div>

            {(activeRun && (explanationLineage.length > 0 || processLineage.length > 0)) && (
              <div className="mt-5 grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,0.98fr)] gap-4">
                <ExplanationCard
                  title="这轮结果是怎么推出来的"
                  summary={explanation?.summary || '后台先抽出同步对话的信号，再依次判断短记忆点、人设修正和 Skill 候选。'}
                >
                  <div className="mb-3 flex flex-wrap gap-2">
                    {explanation?.state && <StateBadge label={String(explanation.state)} tone="info" />}
                    {explanation?.mode && <StateBadge label={String(explanation.mode)} tone="neutral" />}
                    <StateBadge label={`总模型耗时 ${totalProcessLatency}`} tone="warning" />
                    <StateBadge label={`${processLineage.length} 次串行调用`} tone="neutral" />
                  </div>
                  <SourceTrail items={explanationLineage} emptyText="暂无来源链路。" />
                </ExplanationCard>

                <ExplanationCard
                  title="中间用了什么提示词"
                  summary="这三步是顺序调用，前一步没返回，后一步不会开始。数据少不等于快，真正慢的是模型响应和串行等待。"
                >
                  <div className="space-y-3">
                    {processLineage.length ? (
                      processLineage.map((item) => (
                        <div
                          key={`${item.label}-${item.value}`}
                          className="rounded-[18px] border border-black/[0.05] bg-[#FAFAFC] p-4 shadow-[0_10px_30px_rgba(15,23,42,0.03)]"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <div className="text-[12px] font-semibold text-gray-400">{item.label}</div>
                              <div className="mt-1 text-[15px] font-bold text-black">{item.value}</div>
                            </div>
                            <StateBadge
                              label={item.mode === 'fallback' ? '降级' : 'AI'}
                              tone={item.mode === 'fallback' ? 'warning' : 'info'}
                            />
                          </div>
                          {item.detail && (
                            <p className="mt-3 text-[12px] leading-relaxed text-gray-600">{item.detail}</p>
                          )}
                        </div>
                      ))
                    ) : (
                      <div className="rounded-[18px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
                        还没有可展示的提示词轨迹。
                      </div>
                    )}
                  </div>
                </ExplanationCard>
              </div>
            )}

            <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {[
                {
                  title: reviewPlan?.memory?.title || '新记忆候选',
                  value: `${memoryDisplayItems.length || newMemoryCandidates.length}`,
                  detail: 'AI 先整理成几个短记忆点，再进入确认流。',
                },
                {
                  title: reviewPlan?.persona?.title || '人设修正点',
                  value: needsPersonaAdjustment ? '需要' : '无需',
                  detail: personaJudgeReason || '独立 skill 先判断本轮是否需要修正。',
                },
                {
                  title: '是否需要新增 Skill',
                  value: needsNewSkill ? '需要' : '不需要',
                  detail: skillJudgeReason || (needsNewSkill ? 'AI 已判断需要新增 Skill。' : '本次做梦没有生成 Skill。'),
                },
                {
                  title: reviewPlan?.knowledge_gap?.title || '知识缺口',
                  value: `${knowledgeGaps.length}`,
                  detail: reviewPlan?.knowledge_gap?.action || '只作为后续补料提示。',
                },
              ].map((item) => (
                <div key={item.title} className="rounded-[18px] border border-black/[0.05] bg-white p-4 shadow-[0_10px_30px_rgba(15,23,42,0.03)]">
                  <div className="text-[12px] font-semibold text-gray-400">{item.title}</div>
                  <div className="mt-1 text-[20px] font-bold text-black">{item.value}</div>
                  <p className="mt-2 text-[12px] leading-relaxed text-gray-500">{item.detail}</p>
                </div>
              ))}
            </div>

            <div className="mt-5 grid grid-cols-1 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)] gap-4">
              <section className="space-y-4">
                <Panel title="整理后的新记忆候选" icon={<Sparkles size={17} />}>{renderMemoryPointList(memoryDisplayItems, '暂无新记忆候选')}</Panel>
                <Panel title="是否需要新增 Skill" icon={<Layers3 size={17} />}>{renderSkillList(skillDisplayItems, needsNewSkill, skillJudgeReason)}</Panel>
              </section>
              <aside className="space-y-4">
                <Panel title="人设修正点" icon={<ShieldCheck size={17} />}>
                  <div className="space-y-3">
                    <div className="rounded-[16px] border border-black/[0.05] bg-[#FAFAFC] p-4">
                      <div className="text-[12px] font-semibold text-gray-400">AI 判断</div>
                      <div className="mt-1 text-[14px] font-bold text-gray-900">{needsPersonaAdjustment ? '需要' : '无需'}</div>
                      <p className="mt-2 text-[12px] leading-relaxed text-gray-500">{personaJudgeReason || '独立 skill 先判断本轮是否需要修正。'}</p>
                    </div>
                    {needsPersonaAdjustment ? (
                      renderItemList(personaAdjustments, '暂无人设修正点')
                    ) : (
                      <div className="rounded-[16px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
                        本轮没有触发人设修正，先保留判断结果。
                      </div>
                    )}
                  </div>
                </Panel>
                <Panel title="知识缺口" icon={<FileText size={17} />}>{renderItemList(knowledgeGaps, '暂无知识缺口')}</Panel>
              </aside>
            </div>
          </main>
        )}

        {step === 'patch' && (
          <main className="rounded-[26px] bg-white border border-black/[0.06] shadow-[0_10px_30px_rgba(15,23,42,0.04)] p-5">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
              <div className="max-w-[760px]">
                <div className="text-[12px] font-semibold text-blue-500">第三步</div>
                <h2 className="mt-1 text-[20px] font-bold text-black">Dream Patch 人工确认</h2>
                <p className="mt-1 text-[13px] leading-relaxed text-gray-500">
                  这里只保留最关键的四件事：要写入哪些短记忆、Skill 要不要去成长页测、人设有没有需要修、这个 Patch 现在是什么状态。
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button onClick={() => setStep('process')} className="inline-flex items-center gap-2 rounded-[14px] bg-[#FAFAFC] px-4 py-2.5 text-[13px] font-bold text-gray-600">
                  <ArrowLeft size={15} />
                  返回处理
                </button>
                <button
                  onClick={exploreDreamCapabilitySources}
                  disabled={!activeRun || capabilitySourceBusy}
                  className="inline-flex items-center gap-2 rounded-[14px] bg-emerald-50 px-4 py-2.5 text-[13px] font-bold text-emerald-700 disabled:opacity-40"
                >
                  {capabilitySourceBusy ? <RefreshCw size={15} className="animate-spin" /> : <Search size={15} />}
                  探索能力源
                </button>
                {patch?.status === 'applied' ? (
                  <button onClick={rollbackPatch} disabled={isRollingBack || !rollback?.can_rollback} className="inline-flex items-center gap-2 rounded-[14px] bg-white border border-black/[0.08] px-4 py-2.5 text-[13px] font-bold text-gray-700 disabled:opacity-40">
                    <RotateCcw size={15} />
                    {isRollingBack ? '回滚中' : '回滚'}
                  </button>
                ) : (
                  <button onClick={applyRun} disabled={!activeRun?.patch_id || isApplying} className="inline-flex items-center gap-2 rounded-[14px] bg-black px-4 py-2.5 text-[13px] font-bold text-white disabled:opacity-40">
                    {isApplying ? <RefreshCw size={15} className="animate-spin" /> : <CheckCircle2 size={15} />}
                    确认写入长期记忆
                  </button>
                )}
                <button onClick={() => setStep('result')} disabled={!activeRun} className="inline-flex items-center gap-2 rounded-[14px] bg-blue-50 px-4 py-2.5 text-[13px] font-bold text-blue-600 disabled:opacity-40">
                  看做梦结果
                  <ArrowRight size={15} />
                </button>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
              {patchKeyStats.map((item) => (
                <div key={item.title} className="rounded-[20px] border border-black/[0.05] bg-[#FAFAFC] p-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[12px] font-semibold text-gray-400">{item.title}</div>
                    <StateBadge label={item.badge} tone={item.tone} />
                  </div>
                  <div className="mt-2 text-[20px] font-bold text-black">{item.value}</div>
                  <p className="mt-2 text-[12px] leading-relaxed text-gray-500">{item.detail}</p>
                </div>
              ))}
            </div>

            <div className="mt-5 grid grid-cols-1 xl:grid-cols-[minmax(0,1.24fr)_minmax(0,0.76fr)] gap-4">
              <section className="space-y-4">
                <Panel title="将写入记忆库" icon={<Sparkles size={17} />}>
                  <div className="mb-4 flex items-center justify-between gap-3 rounded-[16px] bg-[#FAFAFC] px-4 py-3">
                    <div>
                      <div className="text-[12px] font-semibold text-gray-400">本次要确认的内容</div>
                      <div className="mt-1 text-[14px] font-bold text-gray-900">{newMemoryCandidates.length} 条短记忆</div>
                    </div>
                    <StateBadge label="写入长期记忆库" tone="info" />
                  </div>
                  <div className="max-h-[460px] overflow-y-auto pr-1 custom-scrollbar">
                    {renderMemoryPointList(memoryDisplayItems, '暂无新记忆候选')}
                  </div>
                </Panel>

                <Panel title="Skill 候选" icon={<Layers3 size={17} />}>
                  <div className="mb-4 rounded-[16px] border border-black/[0.05] bg-[#FAFAFC] p-4">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                      <div>
                        <div className="text-[12px] font-semibold text-gray-400">是否进入成长页测试</div>
                        <div className="mt-1 text-[14px] font-bold text-gray-900">{needsNewSkill ? '需要测试' : '不新增'}</div>
                      </div>
                      {needsNewSkill ? (
                        <button
                          onClick={() => openSkillDistillation(newSkillCandidates[0]?.candidate_id ? String(newSkillCandidates[0].candidate_id) : undefined)}
                          className="inline-flex items-center gap-1.5 self-start rounded-[10px] bg-emerald-50 px-3 py-2 text-[12px] font-bold text-emerald-700 transition hover:bg-emerald-100"
                        >
                          去skill沉淀验证
                          <ArrowRight size={13} />
                        </button>
                      ) : (
                        <StateBadge label="无需测试" tone="neutral" />
                      )}
                    </div>
                    <p className="mt-3 text-[12px] leading-relaxed text-gray-500">
                      {skillJudgeReason || (needsNewSkill ? '这轮抽出了可复用的行为模式。' : '这轮没有出现新的可复用行为能力。')}
                    </p>
                  </div>
                  <div className="max-h-[420px] overflow-y-auto pr-1 custom-scrollbar">
                    {renderSkillList(skillDisplayItems, needsNewSkill, skillJudgeReason)}
                  </div>
                </Panel>
              </section>

              <aside className="space-y-4 xl:sticky xl:top-6 xl:self-start">
                <Panel title="人设修正" icon={<ShieldCheck size={17} />}>
                  <div className="rounded-[16px] border border-black/[0.05] bg-[#FAFAFC] p-4">
                    <div className="text-[12px] font-semibold text-gray-400">AI 判断</div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <StateBadge label={needsPersonaAdjustment ? '需要修正' : '无需修正'} tone={needsPersonaAdjustment ? 'warning' : 'neutral'} />
                      <span className="text-[13px] font-semibold text-gray-900">
                        {needsPersonaAdjustment ? '有待确认的修正建议。' : '这轮没有稳定的人设偏差。'}
                      </span>
                    </div>
                    <p className="mt-2 text-[12px] leading-relaxed text-gray-500">
                      {personaJudgeReason || (needsPersonaAdjustment ? 'AI 已给出待确认修正。' : '这轮没有需要修正的信号。')}
                    </p>
                  </div>
                  {needsPersonaAdjustment ? (
                    <details className="mt-3 rounded-[16px] border border-black/[0.05] bg-white p-3">
                      <summary className="cursor-pointer list-none text-[12px] font-semibold text-gray-700">
                        查看待确认修正点（{personaAdjustments.length} 条）
                      </summary>
                      <div className="mt-3">{renderItemList(personaAdjustments, '暂无人设修正点')}</div>
                    </details>
                  ) : (
                    <div className="mt-3 rounded-[16px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
                      本轮只保留判断结果，不再展开更多修正内容。
                    </div>
                  )}
                </Panel>

                <Panel title="知识缺口" icon={<FileText size={17} />}>
                  {knowledgeGaps.length ? (
                    <div className="space-y-2">
                      {knowledgeGaps.slice(0, 2).map((item, index) => (
                        <div key={`${itemTitle(item, 'knowledge-gap')}-${index}`} className="rounded-[16px] bg-[#FAFAFC] p-4">
                          <div className="text-[12px] font-semibold text-gray-900">{itemTitle(item, `知识缺口 ${index + 1}`)}</div>
                          <p className="mt-1 text-[12px] leading-relaxed text-gray-500">
                            {compact(String(item.content || item.why_it_matters || ''), 96)}
                          </p>
                        </div>
                      ))}
                      {knowledgeGaps.length > 2 && (
                        <div className="text-[11px] text-gray-400">还有 {knowledgeGaps.length - 2} 条未展开。</div>
                      )}
                    </div>
                  ) : (
                    <div className="rounded-[16px] border border-dashed border-black/[0.08] bg-[#FAFAFC] p-4 text-[12px] leading-relaxed text-gray-500">
                      暂无知识缺口。
                    </div>
                  )}
                </Panel>

                <div className="rounded-[22px] bg-[#FAFAFC] border border-black/[0.05] p-5">
                  <div className="text-[12px] font-semibold text-gray-400">Patch 状态</div>
                  <div className="mt-1 text-[22px] font-bold text-black">{patch ? statusLabel[patch.status] || patch.status : '未生成'}</div>
                  <p className="mt-2 text-[12px] leading-relaxed text-gray-500">
                    {patch?.summary || '还没有生成 Dream Patch。'}
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <StateBadge label={rollback?.can_rollback ? '可回滚' : '暂不可回滚'} tone={rollback?.can_rollback ? 'success' : 'neutral'} />
                    <StateBadge label={activeRun?.patch_id ? '已有 Patch' : '未生成 Patch'} tone={activeRun?.patch_id ? 'info' : 'neutral'} />
                  </div>
                  <p className="mt-3 text-[12px] leading-relaxed text-gray-500">
                    {rollback?.can_rollback ? '应用后写入的记忆会带着本次 Patch 标记，方便后续回滚。' : rollback?.reason || '还没有应用，所以暂时不需要回滚。'}
                  </p>
                </div>
              </aside>
            </div>
          </main>
        )}

        {step === 'result' && (
          <main className="rounded-[26px] bg-white border border-black/[0.06] shadow-[0_10px_30px_rgba(15,23,42,0.04)] p-6">
            <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-5">
              <div>
                <div className="inline-flex items-center gap-2 rounded-full bg-blue-50 px-3 py-1.5 text-[12px] font-bold text-blue-600">
                  <Clock3 size={14} />
                  {activeRun ? formatDate(activeRun.run_date) : formatDate(runDate)}
                </div>
                <h2 className="mt-4 text-[28px] font-bold tracking-tight text-black">本次做梦结果</h2>
                <p className="mt-2 max-w-[680px] text-[14px] leading-relaxed text-gray-500">
                  {reviewPlan?.summary || patch?.summary || activeRun?.summary?.headline || '还没有生成结果。'}
                </p>
              </div>
              <div className="flex gap-2">
                <button onClick={() => setStep('patch')} className="inline-flex items-center gap-2 rounded-[14px] bg-[#FAFAFC] px-4 py-2.5 text-[13px] font-bold text-gray-600">
                  <ArrowLeft size={15} />
                  回到 Patch
                </button>
                <button onClick={() => changeDate(today())} className="inline-flex items-center gap-2 rounded-[14px] bg-black px-4 py-2.5 text-[13px] font-bold text-white">
                  新做一场梦
                </button>
              </div>
            </div>

            <div className="mt-6 grid grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                ['读取对话', `${activeRun?.source_observation_count || 0}`],
                ['信号', `${activeRun?.signal_count || 0}`],
                ['记忆候选', `${activeRun?.memory_change_count || 0}`],
                ['状态', patch ? statusLabel[patch.status] || patch.status : '未生成'],
              ].map(([label, value]) => (
                <div key={label} className="rounded-[20px] bg-[#FAFAFC] border border-black/[0.04] p-5">
                  <div className="text-[12px] font-semibold text-gray-400">{label}</div>
                  <div className="mt-1 text-[22px] font-bold text-black">{value}</div>
                </div>
              ))}
            </div>

            <div className="mt-6 grid grid-cols-1 lg:grid-cols-3 gap-4">
              <Panel title="已确认写入的新记忆">{renderItemList(newMemoryCandidates, '无新记忆')}</Panel>
              <Panel title="是否需要新增 Skill">{renderSkillList(skillDisplayItems, needsNewSkill, skillJudgeReason)}</Panel>
              <Panel title="人设修正摘要">{renderItemList(personaAdjustments, '无人设变化')}</Panel>
            </div>
          </main>
        )}
      </div>
    </div>
  );
};

const Panel: React.FC<{ title: string; icon?: React.ReactNode; children: React.ReactNode }> = ({ title, icon, children }) => (
  <section className="rounded-[22px] bg-white border border-black/[0.06] p-5 shadow-[0_10px_30px_rgba(15,23,42,0.03)]">
    <div className="mb-4 flex items-center gap-2">
      {icon && <div className="w-8 h-8 rounded-2xl bg-[#F3F8FF] text-blue-500 flex items-center justify-center">{icon}</div>}
      <h3 className="text-[15px] font-bold text-black">{title}</h3>
    </div>
    {children}
  </section>
);
