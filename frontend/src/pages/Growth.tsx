import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Archive,
  ArrowRight,
  Ban,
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
import { api, postJson } from '../lib/api';
import { useAppContext } from '../store/AppContext';
import { SkillCallLog, SkillCandidate, SkillCandidateStatus, SkillRecord } from '../types';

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

const compactId = (value: string) => (value.length > 18 ? `${value.slice(0, 18)}...` : value);

export const Growth: React.FC = () => {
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
      const fallback = candidateResult.skill_candidates.find((item) => pendingStatuses.includes(item.status))
        || candidateResult.skill_candidates.find((item) => item.status === 'enabled')
        || candidateResult.skill_candidates[0];
      if (requested || fallback) {
        const chosen = (requested || fallback)!;
        const next = chosen.candidate_id;
        setSelectedId(next);
        setSearchParams({ candidate_id: next }, { replace: true });
        if (chosen.status === 'enabled') setTab('enabled');
        if (pendingStatuses.includes(chosen.status)) setTab('pending');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取成长记录失败');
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

  return (
    <div className="flex-1 overflow-y-auto bg-[#F7F8FA] p-5 lg:p-7">
      <div className="mx-auto flex min-h-full max-w-[1320px] flex-col gap-5">
        <header className="flex flex-col gap-4 border-b border-black/[0.06] pb-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[12px] font-semibold text-emerald-700">
              <Sprout size={15} />
              V1.1 <ArrowRight size={12} /> V1.2
            </div>
            <h1 className="mt-2 text-[27px] font-bold text-gray-950">成长</h1>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Metric label="待验证" value={pending.length} />
            <Metric label="已启用" value={enabled.length} />
            <Metric label="已测试" value={tested.length} />
            <Metric label="近期调用" value={runtimeLogs.length} />
          </div>
        </header>

        {(error || message) && (
          <div className={`rounded-[8px] border px-4 py-3 text-[13px] font-medium ${
            error ? 'border-red-100 bg-red-50 text-red-700' : 'border-emerald-100 bg-emerald-50 text-emerald-700'
          }`}>
            {error || message}
          </div>
        )}

        <div className="flex w-fit gap-1 rounded-[8px] border border-black/[0.06] bg-white p-1">
          {([
            ['pending', '待验证', pending.length],
            ['enabled', '已启用', enabled.length],
            ['calls', '调用记录', runtimeLogs.length],
          ] as [GrowthTab, string, number][]).map(([key, label, count]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`min-w-[98px] rounded-[6px] px-3 py-2 text-[13px] font-semibold transition ${
                tab === key ? 'bg-gray-950 text-white' : 'text-gray-500 hover:bg-gray-50'
              }`}
            >
              {label} <span className={tab === key ? 'text-white/60' : 'text-gray-400'}>{count}</span>
            </button>
          ))}
        </div>

        {tab === 'calls' ? (
          <CallLogView logs={runtimeLogs} />
        ) : (
          <div className="grid min-h-[620px] grid-cols-1 gap-4 xl:grid-cols-[290px_minmax(0,1fr)]">
            <section className="overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
              <div className="border-b border-black/[0.05] px-4 py-3 text-[12px] font-semibold text-gray-400">
                {tab === 'pending' ? '候选能力' : '已启用能力'}
              </div>
              {loading ? (
                <div className="p-5 text-[13px] text-gray-400">读取中...</div>
              ) : tabCandidates.length ? (
                <div className="divide-y divide-black/[0.05]">
                  {tabCandidates.map((candidate) => (
                    <button
                      key={candidate.candidate_id}
                      onClick={() => selectCandidate(candidate)}
                      className={`w-full px-4 py-4 text-left transition ${
                        visibleCandidate?.candidate_id === candidate.candidate_id ? 'bg-emerald-50/70' : 'hover:bg-gray-50'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="text-[13px] font-bold text-gray-900">{candidate.display_name}</div>
                        <StatusBadge status={candidate.status} />
                      </div>
                      <p className="mt-2 line-clamp-2 text-[12px] leading-relaxed text-gray-500">{candidate.description}</p>
                      <div className="mt-2 text-[11px] text-gray-400">{formatTime(candidate.updated_at)}</div>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="p-6">
                  <div className="text-[13px] font-semibold text-gray-900">暂时没有候选</div>
                  <p className="mt-2 text-[12px] leading-relaxed text-gray-500">
                    先去「做梦」页跑一次新对话或整理流程，生成 Skill Candidate 后这里才会出现待验证项。
                  </p>
                  <button
                    type="button"
                    onClick={() => navigate('/dream')}
                    className="mt-4 inline-flex items-center rounded-[8px] border border-black/[0.08] bg-gray-950 px-3 py-2 text-[12px] font-semibold text-white transition hover:bg-gray-800"
                  >
                    去做梦
                  </button>
                </div>
              )}
            </section>

            {visibleCandidate ? (
              <CandidateDetail
                candidate={visibleCandidate}
                configReady={config.configured}
                logs={candidateLogs}
                registeredSkill={skills.find((item) => item.config?.candidate_id === visibleCandidate.candidate_id)}
                action={action}
                onAction={execute}
                onOpenConfig={() => navigate('/config')}
              />
            ) : (
              <section className="flex min-h-[420px] flex-col items-center justify-center rounded-[8px] border border-dashed border-black/[0.12] bg-white px-6 text-center">
                <div className="max-w-sm text-[13px] leading-relaxed text-gray-500">
                  这里会显示选中的 Candidate 详情、Sandbox 对比和调用证据。
                </div>
                <button
                  type="button"
                  onClick={() => navigate('/dream')}
                  className="mt-4 inline-flex items-center rounded-[8px] border border-black/[0.08] bg-gray-950 px-3 py-2 text-[12px] font-semibold text-white transition hover:bg-gray-800"
                >
                  去做梦生成候选
                </button>
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

const Metric: React.FC<{ label: string; value: number }> = ({ label, value }) => (
  <div className="min-w-[106px] rounded-[8px] border border-black/[0.06] bg-white px-4 py-3">
    <div className="text-[11px] font-semibold text-gray-400">{label}</div>
    <div className="mt-1 text-[22px] font-bold text-gray-900">{value}</div>
  </div>
);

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
  const steps = [
    { label: '做梦发现', done: !!candidate.source_patch_id },
    { label: '候选生成', done: true },
    { label: 'Sandbox 测试', done: !!candidate.latest_sandbox && candidate.latest_sandbox.status === 'completed' },
    { label: '人工启用', done: candidate.status === 'enabled' },
    { label: '对话使用', done: logs.length > 0 },
  ];
  const sandbox = candidate.latest_sandbox;

  return (
    <section className="overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
      <div className="flex flex-col gap-4 border-b border-black/[0.05] p-5 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Layers3 size={16} className="text-emerald-700" />
            <h2 className="text-[18px] font-bold text-gray-950">{candidate.display_name}</h2>
            <StatusBadge status={candidate.status} />
          </div>
          <p className="mt-2 max-w-[700px] text-[13px] leading-relaxed text-gray-500">{candidate.description}</p>
        </div>
        {candidate.status !== 'enabled' && candidate.status !== 'rejected' && candidate.status !== 'archived' && (
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => onAction('test')}
              disabled={!!action || !configReady}
              className="inline-flex items-center gap-2 rounded-[7px] bg-gray-950 px-3.5 py-2.5 text-[12px] font-bold text-white disabled:opacity-40"
            >
              {action === 'test' ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />}
              运行测试
            </button>
            {candidate.status === 'ready_for_review' && (
              <button
                onClick={() => onAction('promote')}
                disabled={!!action}
                className="inline-flex items-center gap-2 rounded-[7px] bg-emerald-600 px-3.5 py-2.5 text-[12px] font-bold text-white disabled:opacity-40"
              >
                <CheckCircle2 size={14} />
                确认启用
              </button>
            )}
            <button onClick={() => onAction('reject')} disabled={!!action} className="rounded-[7px] border border-black/[0.08] p-2.5 text-gray-500 hover:text-red-600" title="拒绝候选">
              <Ban size={14} />
            </button>
            <button onClick={() => onAction('archive')} disabled={!!action} className="rounded-[7px] border border-black/[0.08] p-2.5 text-gray-500" title="归档候选">
              <Archive size={14} />
            </button>
          </div>
        )}
      </div>

      <div className="border-b border-black/[0.05] px-5 py-4">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          {steps.map((step, index) => (
            <div key={step.label} className="relative flex items-center gap-2 py-2">
              <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${
                step.done ? 'bg-emerald-600 text-white' : 'bg-gray-100 text-gray-400'
              }`}>
                {step.done ? <CheckCircle2 size={13} /> : index + 1}
              </span>
              <span className={`text-[12px] font-semibold ${step.done ? 'text-gray-800' : 'text-gray-400'}`}>{step.label}</span>
            </div>
          ))}
        </div>
      </div>

      {!configReady && candidate.status !== 'enabled' && (
        <div className="flex flex-col gap-3 border-b border-amber-100 bg-amber-50 px-5 py-4 text-[13px] text-amber-800 sm:flex-row sm:items-center sm:justify-between">
          <span>Sandbox 需要已启用的真实模型。</span>
          <button onClick={onOpenConfig} className="inline-flex items-center gap-2 rounded-[7px] bg-white px-3 py-2 font-bold text-amber-800">
            <Settings size={14} />
            前往配置
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 divide-y divide-black/[0.05] lg:grid-cols-[360px_minmax(0,1fr)] lg:divide-x lg:divide-y-0">
        <div className="space-y-5 p-5">
          <DetailBlock title="来源" icon={<Sprout size={14} />}>
            <p>{candidate.source_refs[0]?.reason || '来自一次 Dream Patch 的关系表达信号。'}</p>
            <p className="mt-2 text-gray-400">Patch {compactId(candidate.source_patch_id)}</p>
          </DetailBlock>
          <DetailBlock title="触发条件" icon={<Clock3 size={14} />}>
            <p>{candidate.trigger_rule}</p>
          </DetailBlock>
          <DetailBlock title="禁止行为" icon={<FileText size={14} />}>
            <ul className="space-y-1.5">
              {candidate.forbidden_behaviors.map((item) => <li key={item}>- {item}</li>)}
            </ul>
          </DetailBlock>
          <DetailBlock title="是什么" icon={<Layers3 size={14} />}>
            <p>{candidate.what_is_skill || candidate.description}</p>
          </DetailBlock>
          <DetailBlock title="为什么新增" icon={<Sprout size={14} />}>
            <p>{candidate.why_this_skill || candidate.skill_purpose || candidate.review_note || candidate.description}</p>
          </DetailBlock>
          <DetailBlock title="有什么用" icon={<ArrowRight size={14} />}>
            <p>{candidate.usage || candidate.skill_purpose || candidate.description}</p>
          </DetailBlock>
          <DetailBlock title="怎么测" icon={<FlaskConical size={14} />}>
            <p>{candidate.skill_test_plan || candidate.eval_cases.map((item) => item.title).join(' · ') || '可直接去 Sandbox 做对比测试'}</p>
          </DetailBlock>
          <DetailBlock title="参考关系" icon={<History size={14} />}>
            <p>{candidate.source_relationships?.join(' · ') || 'Dream Patch 的关系信号'}</p>
          </DetailBlock>
          {registeredSkill && (
            <DetailBlock title="Registry" icon={<CheckCircle2 size={14} />}>
              <p>{registeredSkill.trigger_rule}</p>
              <p className="mt-2 text-emerald-700">已启用于正式对话</p>
            </DetailBlock>
          )}
        </div>

        <div className="min-w-0 p-5">
          <div className="mb-4 rounded-[12px] border border-black/[0.06] bg-[#F7FAFC] p-4">
            <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-gray-400">Skill 说明</div>
            <div className="mt-2 text-[13px] leading-relaxed text-gray-700">
              {candidate.skill_purpose || candidate.why_this_skill || candidate.description}
            </div>
            <div className="mt-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-gray-400">测试方式</div>
            <div className="mt-2 text-[13px] leading-relaxed text-gray-700">
              {candidate.skill_test_plan || candidate.eval_cases.map((item) => item.title).join(' \u00b7 ') || '\u53ef\u76f4\u63a5\u53bb Sandbox \u505a\u5bf9\u6bd4\u6d4b\u8bd5'}
            </div>
          </div>
          <div className="mb-4 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[14px] font-bold text-gray-900">
              <FlaskConical size={16} className="text-blue-600" />
              Sandbox 对比
            </div>
            {sandbox && <span className="text-[11px] text-gray-400">{sandbox.model.name || sandbox.model.provider} · {formatTime(sandbox.completed_at)}</span>}
          </div>
          {sandbox?.case_results?.length ? (
            <div className="space-y-5">
              {sandbox.case_results.map((result) => (
                <div key={result.case_id}>
                  <div className="mb-3 text-[12px] font-semibold text-gray-500">
                    {result.title} · {result.speaker_identity} / {result.relationship}
                  </div>
                  <div className="mb-3 rounded-[7px] bg-gray-50 px-3 py-2 text-[13px] text-gray-700">{result.input}</div>
                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                    <Comparison label="未使用 Skill" text={result.baseline_response} />
                    <Comparison label="模拟使用 Skill" text={result.candidate_response} active />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="flex min-h-[170px] items-center justify-center border border-dashed border-black/[0.1] text-[13px] text-gray-400">
              尚无 Sandbox 结果
            </div>
          )}

          <div className="mt-6 border-t border-black/[0.05] pt-5">
            <div className="mb-3 flex items-center gap-2 text-[14px] font-bold text-gray-900">
              <History size={16} className="text-gray-500" />
              实际调用证据
            </div>
            {logs.length ? (
              <div className="divide-y divide-black/[0.05]">
                {logs.slice(0, 5).map((log) => (
                  <div key={log.skill_call_id} className="flex gap-4 py-3 text-[12px]">
                    <div className="w-[94px] shrink-0 text-gray-400">{formatTime(log.created_at)}</div>
                    <div className="min-w-0">
                      <div className="font-semibold text-gray-700">{String(log.metadata.relationship || '关系场景')}</div>
                      <div className="mt-1 truncate text-gray-500">{log.output_summary}</div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-[13px] text-gray-400">尚无正式对话调用</div>
            )}
          </div>
        </div>
      </div>

      <details className="border-t border-black/[0.05] px-5 py-4">
        <summary className="cursor-pointer text-[13px] font-semibold text-gray-600">SKILL.md</summary>
        <pre className="mt-4 overflow-x-auto rounded-[7px] bg-[#F7F8FA] p-4 text-[12px] leading-relaxed text-gray-700">{candidate.skill_md_content}</pre>
      </details>
    </section>
  );
};

const DetailBlock: React.FC<{ title: string; icon: React.ReactNode; children: React.ReactNode }> = ({ title, icon, children }) => (
  <div>
    <div className="mb-2 flex items-center gap-2 text-[12px] font-bold text-gray-800">
      {icon}
      {title}
    </div>
    <div className="text-[12px] leading-relaxed text-gray-500">{children}</div>
  </div>
);

const Comparison: React.FC<{ label: string; text: string; active?: boolean }> = ({ label, text, active }) => (
  <div className={`min-h-[105px] rounded-[7px] border p-3 ${active ? 'border-emerald-200 bg-emerald-50/60' : 'border-black/[0.06] bg-gray-50'}`}>
    <div className={`text-[11px] font-bold ${active ? 'text-emerald-700' : 'text-gray-400'}`}>{label}</div>
    <p className="mt-2 whitespace-pre-wrap text-[13px] leading-relaxed text-gray-700">{text}</p>
  </div>
);

const CallLogView: React.FC<{ logs: SkillCallLog[] }> = ({ logs }) => (
  <section className="overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
    <div className="hidden grid-cols-[128px_170px_130px_minmax(180px,1fr)] gap-4 border-b border-black/[0.05] px-5 py-3 text-[11px] font-bold text-gray-400 md:grid">
      <span>时间</span>
      <span>能力</span>
      <span>关系</span>
      <span>输出摘要</span>
    </div>
    {logs.length ? logs.map((log) => (
      <div key={log.skill_call_id} className="flex flex-col gap-2 border-b border-black/[0.04] px-5 py-4 text-[12px] last:border-0 md:grid md:grid-cols-[128px_170px_130px_minmax(180px,1fr)] md:gap-4">
        <span className="text-gray-400">{formatTime(log.created_at)}</span>
        <span className="font-semibold text-gray-800">{log.skill_key}</span>
        <span className="text-gray-600">{String(log.metadata.relationship || '--')}</span>
        <span className="truncate text-gray-500">{log.output_summary}</span>
      </div>
    )) : (
      <div className="p-10 text-center text-[13px] text-gray-400">尚无正式对话调用</div>
    )}
  </section>
);
