import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Archive,
  Ban,
  ChevronDown,
  ChevronRight,
  CheckCircle2,
  Clock3,
  FileText,
  FlaskConical,
  History,
  Layers3,
  Play,
  RefreshCw,
  Settings,
  Sprout,
} from 'lucide-react';
import { api, postJson } from '../../lib/api';
import { useAppContext } from '../../store/AppContext';
import { SkillCallLog, SkillCandidate, SkillCandidateStatus, SkillRecord } from '../../types';
import { buildCandidatePreviewModel } from './skillManagementModel';

type GrowthTab = 'pending' | 'enabled' | 'calls';

const pendingStatuses: SkillCandidateStatus[] = ['candidate', 'testing', 'ready_for_review'];
const statusLabels: Record<SkillCandidateStatus, string> = {
  candidate: '待测试',
  testing: '测试中',
  ready_for_review: '待确认',
  enabled: '已启用',
  rejected: '已拒绝',
  archived: '已归档',
};

const formatTime = (value?: string | null) => {
  if (!value) return '--';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
};

export const SkillDistillationPanel: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { config } = useAppContext();
  const [tab, setTab] = useState<GrowthTab>('pending');
  const [candidates, setCandidates] = useState<SkillCandidate[]>([]);
  const [skills, setSkills] = useState<SkillRecord[]>([]);
  const [logs, setLogs] = useState<SkillCallLog[]>([]);
  const [selectedId, setSelectedId] = useState(searchParams.get('candidate_id') || '');
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const loadData = async (preferredId = selectedId) => {
    setLoading(true);
    setError('');
    try {
      const [candidateResult, skillResult, logResult] = await Promise.all([
        api<{ skill_candidates: SkillCandidate[] }>('/api/skill-candidates'),
        api<{ skills: SkillRecord[] }>('/api/skills'),
        api<{ skill_call_logs: SkillCallLog[] }>('/api/skill-calls?limit=100'),
      ]);
      setCandidates(candidateResult.skill_candidates);
      setSkills(skillResult.skills);
      setLogs(logResult.skill_call_logs);
      const requested = candidateResult.skill_candidates.find((item) => item.candidate_id === preferredId);
      const fallback = requested
        || candidateResult.skill_candidates.find((item) => pendingStatuses.includes(item.status))
        || candidateResult.skill_candidates.find((item) => item.status === 'enabled')
        || candidateResult.skill_candidates[0];
      if (fallback) {
        setSelectedId(fallback.candidate_id);
        setSearchParams({ candidate_id: fallback.candidate_id }, { replace: true });
        if (fallback.status === 'enabled') setTab('enabled');
        if (pendingStatuses.includes(fallback.status)) setTab('pending');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取 skill 沉淀记录失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData(searchParams.get('candidate_id') || '').catch(() => {});
  }, []);

  const pending = candidates.filter((item) => pendingStatuses.includes(item.status));
  const enabled = candidates.filter((item) => item.status === 'enabled');
  const tested = candidates.filter((item) => item.latest_sandbox?.status === 'completed');
  const runtimeLogs = logs.filter((item) => item.caller === 'agent.chat');
  const tabCandidates = tab === 'enabled' ? enabled : pending;
  const selectedCandidate = candidates.find((item) => item.candidate_id === selectedId) || null;
  const visibleCandidate = tab === 'calls'
    ? selectedCandidate
    : tabCandidates.find((item) => item.candidate_id === selectedId) || tabCandidates[0] || null;

  useEffect(() => {
    if (tab === 'calls' || !tabCandidates.length) return;
    if (!tabCandidates.some((item) => item.candidate_id === selectedId)) {
      const next = tabCandidates[0].candidate_id;
      setSelectedId(next);
      setSearchParams({ candidate_id: next }, { replace: true });
    }
  }, [tab, candidates]);

  const candidateLogs = useMemo(
    () => logs.filter((item) => item.metadata?.candidate_id === visibleCandidate?.candidate_id),
    [logs, visibleCandidate],
  );

  const selectCandidate = (candidate: SkillCandidate) => {
    setSelectedId(candidate.candidate_id);
    setSearchParams({ candidate_id: candidate.candidate_id });
  };

  const execute = async (kind: 'test' | 'promote' | 'reject' | 'archive') => {
    if (!visibleCandidate || action) return;
    if (kind === 'test' && !config.configured) {
      setError('请先启用一个真实模型，再执行 Sandbox 对比。');
      return;
    }
    setAction(kind);
    setError('');
    setMessage('');
    try {
      const next = await postJson<SkillCandidate>(
        `/api/skill-candidates/${encodeURIComponent(visibleCandidate.candidate_id)}/${kind}`,
        {},
      );
      const successText = {
        test: 'Sandbox 对比已经生成，等待人工确认。',
        promote: '该能力已启用，匹配的对话会留下调用证据。',
        reject: '该候选已拒绝。',
        archive: '该候选已归档。',
      };
      setMessage(successText[kind]);
      await loadData(next.candidate_id);
      if (kind === 'promote') setTab('enabled');
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败');
    } finally {
      setAction('');
    }
  };

  const tabItems = [
    ['pending', '待验证', pending.length],
    ['enabled', '已启用', enabled.length],
    ['calls', '调用记录', runtimeLogs.length],
  ] as [GrowthTab, string, number][];

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-3 xl:grid-cols-[340px_minmax(0,1fr)]">
      <section className="flex min-h-0 flex-col overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
        <div className="shrink-0 border-b border-black/[0.05] p-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[15px] font-bold text-gray-950">
              <Sprout size={17} className="text-emerald-700" />
              skill沉淀
            </div>
            <span className="text-[12px] font-semibold text-gray-400">已测试 {tested.length}</span>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-1 rounded-[8px] bg-[#F4F5F7] p-1">
            {tabItems.map(([key, label, count]) => (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                className={`rounded-[7px] px-2 py-2 text-[12px] font-bold transition ${
                  tab === key ? 'bg-black text-white' : 'text-gray-500 hover:bg-white'
                }`}
              >
                {label} <span className={tab === key ? 'text-white/60' : 'text-gray-400'}>{count}</span>
              </button>
            ))}
          </div>
          {(error || message) && (
            <div className={`mt-3 rounded-[8px] border px-3 py-2 text-[12px] font-semibold ${
              error ? 'border-red-100 bg-red-50 text-red-700' : 'border-emerald-100 bg-emerald-50 text-emerald-700'
            }`}>
              {error || message}
            </div>
          )}
        </div>

        {tab === 'calls' ? (
          <CallLogList logs={runtimeLogs} />
        ) : loading ? (
          <div className="p-5 text-[13px] text-gray-400">读取中...</div>
        ) : tabCandidates.length ? (
          <div className="min-h-0 flex-1 divide-y divide-black/[0.05] overflow-y-auto">
            {tabCandidates.map((candidate) => (
              <button
                key={candidate.candidate_id}
                type="button"
                onClick={() => selectCandidate(candidate)}
                className={`w-full px-3 py-3 text-left transition ${
                  visibleCandidate?.candidate_id === candidate.candidate_id ? 'bg-emerald-50/80' : 'hover:bg-gray-50'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 text-[13px] font-bold text-gray-950">{candidate.display_name}</div>
                  <StatusBadge status={candidate.status} />
                </div>
                <p className="mt-2 line-clamp-2 text-[12px] leading-5 text-gray-500">{candidate.description}</p>
                <div className="mt-2 flex items-center justify-between gap-2 text-[11px] font-semibold text-gray-400">
                  <span>{candidate.skill_type}</span>
                  <span>{formatTime(candidate.updated_at)}</span>
                </div>
              </button>
            ))}
          </div>
        ) : (
          <div className="p-6">
            <div className="text-[13px] font-semibold text-gray-900">暂时没有候选</div>
            <p className="mt-2 text-[12px] leading-5 text-gray-500">
              先去做梦页跑一次新对话整理，生成 Skill Candidate 后这里会出现待验证项。
            </p>
            <button
              type="button"
              onClick={() => navigate('/dream')}
              className="mt-4 rounded-[8px] bg-black px-3 py-2 text-[12px] font-semibold text-white"
            >
              去做梦
            </button>
          </div>
        )}
      </section>

      {tab === 'calls' ? (
        <CallLogDetail logs={runtimeLogs} />
      ) : visibleCandidate ? (
        <CandidateDetail
          candidate={visibleCandidate}
          configReady={config.configured}
          logs={candidateLogs}
          registeredSkill={skills.find((item) => item.config?.candidate_id === visibleCandidate.candidate_id)}
          action={action}
          onAction={execute}
          onOpenConfig={() => {
            localStorage.setItem('app_config_tab', 'models');
            navigate('/config');
          }}
        />
      ) : (
        <section className="flex min-h-0 items-center justify-center rounded-[8px] border border-dashed border-black/[0.12] bg-white p-6 text-center text-[13px] text-gray-500">
          选择一个 skill 后，这里会直接预览 SKILL.md、测试结果和调用证据。
        </section>
      )}
    </div>
  );
};

const StatusBadge: React.FC<{ status: SkillCandidateStatus }> = ({ status }) => {
  const classes = status === 'enabled'
    ? 'bg-emerald-50 text-emerald-700'
    : status === 'ready_for_review'
      ? 'bg-blue-50 text-blue-700'
      : status === 'rejected'
        ? 'bg-red-50 text-red-600'
        : 'bg-gray-100 text-gray-500';
  return <span className={`shrink-0 rounded-[6px] px-2 py-1 text-[11px] font-bold ${classes}`}>{statusLabels[status]}</span>;
};

const CandidateDetail: React.FC<{
  candidate: SkillCandidate;
  configReady: boolean;
  logs: SkillCallLog[];
  registeredSkill?: SkillRecord;
  action: string;
  onAction: (action: 'test' | 'promote' | 'reject' | 'archive') => void;
  onOpenConfig: () => void;
}> = ({ candidate, configReady, logs, registeredSkill, action, onAction, onOpenConfig }) => {
  const sandbox = candidate.latest_sandbox;
  const canAct = candidate.status !== 'enabled' && candidate.status !== 'rejected' && candidate.status !== 'archived';
  const preview = buildCandidatePreviewModel(candidate, logs);
  const [previewExpanded, setPreviewExpanded] = useState(preview.defaultExpanded);

  useEffect(() => {
    setPreviewExpanded(preview.defaultExpanded);
  }, [candidate.candidate_id, preview.defaultExpanded]);

  return (
    <section className="flex min-h-0 flex-col overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
      <div className="shrink-0 border-b border-black/[0.05] p-4">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Layers3 size={16} className="text-emerald-700" />
              <h2 className="text-[18px] font-bold text-gray-950">{candidate.display_name}</h2>
              <StatusBadge status={candidate.status} />
            </div>
            <p className="mt-2 max-w-[920px] text-[13px] leading-6 text-gray-600">{candidate.description}</p>
          </div>
          {canAct && (
            <div className="flex shrink-0 flex-wrap gap-2">
              <button
                type="button"
                onClick={() => onAction('test')}
                disabled={!!action || !configReady}
                className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-40"
              >
                {action === 'test' ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />}
                运行测试
              </button>
              {candidate.status === 'ready_for_review' && (
                <button
                  type="button"
                  onClick={() => onAction('promote')}
                  disabled={!!action}
                  className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-emerald-600 px-3 text-[13px] font-semibold text-white disabled:opacity-40"
                >
                  <CheckCircle2 size={14} /> 确认启用
                </button>
              )}
              <button type="button" onClick={() => onAction('reject')} disabled={!!action} className="h-9 w-9 rounded-[8px] border border-black/[0.08] text-gray-500 hover:text-red-600 disabled:opacity-40" title="拒绝候选">
                <Ban size={14} className="mx-auto" />
              </button>
              <button type="button" onClick={() => onAction('archive')} disabled={!!action} className="h-9 w-9 rounded-[8px] border border-black/[0.08] text-gray-500 disabled:opacity-40" title="归档候选">
                <Archive size={14} className="mx-auto" />
              </button>
            </div>
          )}
        </div>
      </div>

      {!configReady && candidate.status !== 'enabled' && (
        <div className="flex shrink-0 flex-col gap-2 border-b border-amber-100 bg-amber-50 px-4 py-2 text-[12px] text-amber-800 sm:flex-row sm:items-center sm:justify-between">
          <span>Sandbox 需要已启用的真实模型。</span>
          <button type="button" onClick={onOpenConfig} className="inline-flex h-8 items-center gap-2 rounded-[7px] bg-white px-3 font-bold text-amber-800">
            <Settings size={14} /> 前往配置
          </button>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className="grid gap-3 2xl:grid-cols-[minmax(0,1fr)_380px]">
          <section className="min-w-0 rounded-[8px] border border-black/[0.08] bg-[#F7F8FA] p-3">
            <button
              type="button"
              onClick={() => setPreviewExpanded((expanded) => !expanded)}
              className="flex w-full items-center justify-between gap-3 rounded-[7px] px-1 py-1 text-left text-[13px] font-bold text-gray-950 hover:bg-white"
              aria-expanded={previewExpanded}
            >
              <span className="inline-flex items-center gap-2">
                <FileText size={15} /> {preview.primaryTitle} 预览
              </span>
              <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-gray-500">
                {previewExpanded ? '收起预览' : '展开预览'}
                {previewExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
              </span>
            </button>
            {previewExpanded ? (
              <pre className="mt-3 max-h-[360px] overflow-auto whitespace-pre-wrap rounded-[8px] bg-white p-4 font-mono text-[12px] leading-6 text-gray-800">
                {preview.primaryContent}
              </pre>
            ) : (
              <div className="mt-3 rounded-[8px] border border-dashed border-black/[0.12] bg-white px-3 py-3 text-[12px] leading-5 text-gray-500">
                {preview.collapsedHint}
              </div>
            )}
          </section>

          <aside className="space-y-3">
            <section className="rounded-[8px] border border-black/[0.08] bg-white p-3">
              <div className="mb-3 flex items-center gap-2 text-[13px] font-bold text-gray-950">
                <Clock3 size={15} /> 概要
              </div>
              <div className="space-y-3">
                {preview.summaryItems.map((item) => (
                  <InfoItem key={item.label} label={item.label} text={item.text} />
                ))}
              </div>
            </section>

            <section className="rounded-[8px] border border-black/[0.08] bg-white p-3">
              <div className="mb-3 flex items-center gap-2 text-[13px] font-bold text-gray-950">
                <History size={15} /> 来源与边界
              </div>
              <div className="space-y-3">
                {preview.evidenceItems.map((item) => (
                  <InfoItem key={item.label} label={item.label} text={item.text} />
                ))}
                {registeredSkill && <InfoItem label="启用状态" text={`${registeredSkill.trigger_rule}\n已进入正式对话调用范围`} />}
              </div>
            </section>
          </aside>
        </div>

        <section className="mt-3 rounded-[8px] border border-black/[0.08] bg-white p-3">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[13px] font-bold text-gray-950">
              <FlaskConical size={15} className="text-blue-600" />
              Sandbox 对比
            </div>
            {sandbox && <span className="text-[11px] text-gray-400">{sandbox.model.name || sandbox.model.provider} · {formatTime(sandbox.completed_at)}</span>}
          </div>
          {sandbox?.case_results?.length ? (
            <div className="grid gap-3">
              {sandbox.case_results.map((result) => (
                <div key={result.case_id} className="rounded-[8px] border border-black/[0.06] p-3">
                  <div className="text-[12px] font-semibold text-gray-500">{result.title} · {result.speaker_identity} / {result.relationship}</div>
                  <div className="mt-2 rounded-[7px] bg-gray-50 px-3 py-2 text-[13px] text-gray-700">{result.input}</div>
                  <div className="mt-2 grid grid-cols-1 gap-2 xl:grid-cols-2">
                    <Comparison label="未使用 Skill" text={result.baseline_response} />
                    <Comparison label="模拟使用 Skill" text={result.candidate_response} active />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="flex min-h-[120px] items-center justify-center rounded-[8px] border border-dashed border-black/[0.1] text-[13px] text-gray-400">
              暂无 Sandbox 结果
            </div>
          )}
        </section>

        <section className="mt-3 rounded-[8px] border border-black/[0.08] bg-white p-3">
          <div className="mb-3 flex items-center gap-2 text-[13px] font-bold text-gray-950">
            <History size={15} /> 调用证据
          </div>
          {logs.length ? (
            <div className="divide-y divide-black/[0.05]">
              {logs.slice(0, 8).map((log) => (
                <div key={log.skill_call_id} className="grid gap-1 py-2 text-[12px]">
                  <div className="flex justify-between gap-3">
                    <span className="font-semibold text-gray-700">{String(log.metadata.relationship || '关系场景')}</span>
                    <span className="shrink-0 text-gray-400">{formatTime(log.created_at)}</span>
                  </div>
                  <div className="text-gray-500">{log.output_summary}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-[12px] text-gray-400">暂无正式对话调用</div>
          )}
        </section>
      </div>
    </section>
  );
};

const InfoItem: React.FC<{ label: string; text: string }> = ({ label, text }) => (
  <div>
    <div className="text-[11px] font-bold text-gray-400">{label}</div>
    <div className="mt-1 whitespace-pre-line text-[13px] leading-6 text-gray-700">{text || '未记录'}</div>
  </div>
);

const Comparison: React.FC<{ label: string; text: string; active?: boolean }> = ({ label, text, active }) => (
  <div className={`min-h-[96px] rounded-[7px] border p-3 ${active ? 'border-emerald-200 bg-emerald-50/60' : 'border-black/[0.06] bg-gray-50'}`}>
    <div className={`text-[11px] font-bold ${active ? 'text-emerald-700' : 'text-gray-400'}`}>{label}</div>
    <p className="mt-2 whitespace-pre-wrap text-[13px] leading-6 text-gray-700">{text}</p>
  </div>
);

const CallLogList: React.FC<{ logs: SkillCallLog[] }> = ({ logs }) => (
  <div className="min-h-0 flex-1 overflow-y-auto">
    {logs.length ? logs.map((log) => (
      <div key={log.skill_call_id} className="border-b border-black/[0.04] px-3 py-3 text-[12px] last:border-0">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-gray-900">{log.skill_key}</span>
          <span className="text-gray-400">{formatTime(log.created_at)}</span>
        </div>
        <div className="mt-1 text-gray-500">{log.output_summary}</div>
      </div>
    )) : (
      <div className="p-6 text-[13px] text-gray-400">暂无正式对话调用</div>
    )}
  </div>
);

const CallLogDetail: React.FC<{ logs: SkillCallLog[] }> = ({ logs }) => (
  <section className="min-h-0 overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
    <div className="grid grid-cols-[128px_170px_130px_minmax(180px,1fr)] gap-4 border-b border-black/[0.05] px-4 py-2 text-[11px] font-bold text-gray-400">
      <span>时间</span>
      <span>能力</span>
      <span>关系</span>
      <span>输出摘要</span>
    </div>
    {logs.length ? (
      <div className="min-h-0 overflow-y-auto">
        {logs.map((log) => (
          <div key={log.skill_call_id} className="grid grid-cols-[128px_170px_130px_minmax(180px,1fr)] gap-4 border-b border-black/[0.04] px-4 py-3 text-[12px] last:border-0">
            <span className="text-gray-400">{formatTime(log.created_at)}</span>
            <span className="font-semibold text-gray-800">{log.skill_key}</span>
            <span className="text-gray-600">{String(log.metadata.relationship || '--')}</span>
            <span className="truncate text-gray-500">{log.output_summary}</span>
          </div>
        ))}
      </div>
    ) : (
      <div className="p-10 text-center text-[13px] text-gray-400">暂无正式对话调用</div>
    )}
  </section>
);
