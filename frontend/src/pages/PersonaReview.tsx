import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Edit3,
  Eye,
  FileText,
  Save,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { api, postJson } from '../lib/api';
import { useAppContext } from '../store/AppContext';
import {
  PersonaDailyCandidate,
  PersonaDistillationRun,
  PersonaInsightsDetail,
  PersonaInsightsResult,
  PersonaPublicPersona,
} from '../types';
import {
  buildPersonaReviewPayload,
  buildPersonaReviewSummary,
  buildPublicPersona,
  updateDailyPersonaCandidate,
} from './personaReviewModel';

const listText = (items: string[]) => items.join('\n');
const textList = (value: string) => value.split('\n').map((item) => item.trim()).filter(Boolean);

export const PersonaReview: React.FC = () => {
  const navigate = useNavigate();
  const { runId = '' } = useParams();
  const {
    setPersonaCurrentRun,
    setPersonaInsights,
    setPersonaResult,
  } = useAppContext();
  const [run, setRun] = useState<PersonaDistillationRun | null>(null);
  const [result, setResult] = useState<PersonaInsightsResult | null>(null);
  const [insights, setInsights] = useState<PersonaInsightsDetail | null>(null);
  const [editingPublic, setEditingPublic] = useState(false);
  const [publicDraft, setPublicDraft] = useState<PersonaPublicPersona | null>(null);
  const [evidenceExpanded, setEvidenceExpanded] = useState(false);
  const [candidatesExpanded, setCandidatesExpanded] = useState(false);
  const [sourceExpanded, setSourceExpanded] = useState(false);
  const [editingCandidateId, setEditingCandidateId] = useState('');
  const [candidateDraft, setCandidateDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    api<PersonaDistillationRun>(`/api/persona/distillation-runs/${encodeURIComponent(runId)}`)
      .then((loaded) => {
        if (!active) return;
        setRun(loaded);
        setResult(loaded.persona_result);
        setInsights(loaded.persona_insights);
      })
      .catch((loadError) => {
        if (!active) return;
        setError(loadError instanceof Error ? loadError.message : '加载人设审核内容失败。');
      });
    return () => {
      active = false;
    };
  }, [runId]);

  const publicPersona = useMemo(() => (result ? buildPublicPersona(result) : null), [result]);
  const summary = useMemo(() => (
    result ? buildPersonaReviewSummary(result, insights) : null
  ), [insights, result]);
  const candidates = result?.dailyPersonaCandidates || [];
  const sourceTreatment = insights?.sourceTreatment;

  const beginPublicEdit = () => {
    if (!publicPersona) return;
    setPublicDraft({ ...publicPersona });
    setEditingPublic(true);
  };

  const savePublicEdit = () => {
    if (!result || !publicDraft) return;
    setResult({
      ...result,
      identity: publicDraft.summary,
      style: publicDraft.style,
      interactionPatterns: publicDraft.interactionPatterns,
      antiPatterns: publicDraft.antiPatterns,
      boundaries: publicDraft.boundaries,
      publicPersona: publicDraft,
    });
    setEditingPublic(false);
  };

  const setCandidateStatus = (
    candidate: PersonaDailyCandidate,
    status: PersonaDailyCandidate['status'],
    editedTrait = '',
  ) => {
    if (!result) return;
    setResult({
      ...result,
      dailyPersonaCandidates: updateDailyPersonaCandidate(candidates, candidate.candidate_id, status, editedTrait),
    });
    setEditingCandidateId('');
    setCandidateDraft('');
  };

  const saveReview = async () => {
    if (!result || !insights || !run) return;
    if (run.status === 'saved') {
      navigate('/persona/insights');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const saved = await postJson<PersonaDistillationRun>(
        `/api/persona/distillation-runs/${encodeURIComponent(run.run_id)}/confirm`,
        buildPersonaReviewPayload(result, insights),
      );
      setRun(saved);
      setPersonaCurrentRun(saved);
      if (saved.persona_result) setPersonaResult(saved.persona_result);
      if (saved.persona_insights) setPersonaInsights(saved.persona_insights);
      navigate('/persona/insights');
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : '保存审核结果失败，请稍后再试。');
    } finally {
      setSaving(false);
    }
  };

  if (!result || !insights || !publicPersona) {
    return (
      <div className="flex-1 overflow-y-auto bg-[#FAFAFC] p-6 lg:p-8">
        <button
          type="button"
          onClick={() => navigate('/persona')}
          className="inline-flex items-center gap-2 text-[13px] font-semibold text-gray-500 transition hover:text-black"
        >
          <ArrowLeft size={15} />
          返回人设生成
        </button>
        <div className="mt-16 text-center text-[13px] font-medium text-gray-500">
          {error || '正在加载审核内容...'}
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#FAFAFC]">
      <div className="mx-auto w-full max-w-[980px] px-6 py-6 pb-28 lg:px-8">
        <button
          type="button"
          onClick={() => navigate('/persona')}
          className="inline-flex items-center gap-2 text-[13px] font-semibold text-gray-500 transition hover:text-black"
        >
          <ArrowLeft size={15} />
          返回人设生成
        </button>

        <div className="mt-5 flex flex-col gap-4 border-b border-black/[0.06] pb-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[12px] font-bold text-emerald-700">
              <Sparkles size={15} />
              AI 分层提取完成
            </div>
            <h1 className="mt-2 text-[26px] font-bold text-black">审核人设草稿</h1>
            <p className="mt-1.5 max-w-[660px] text-[13px] leading-6 text-gray-500">
              公开表达默认可用。日常人格推断只有在你明确加入后，才会进入长期人设和聊天上下文。
            </p>
          </div>
          <div className="flex gap-5 text-right">
            <div>
              <div className="text-[20px] font-bold text-black">{summary?.publicSectionCount || 0}</div>
              <div className="text-[11px] font-medium text-gray-400">公开维度</div>
            </div>
            <div>
              <div className="text-[20px] font-bold text-black">{summary?.acceptedCandidateCount || 0}/{summary?.candidateCount || 0}</div>
              <div className="text-[11px] font-medium text-gray-400">已加入增强</div>
            </div>
          </div>
        </div>

        {error && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-red-100 bg-red-50 px-3 py-2.5 text-[13px] font-medium text-red-700">
            <AlertTriangle size={15} />
            {error}
          </div>
        )}

        <section className="mt-6 border-y border-black/[0.07] bg-white px-5 py-5 shadow-[0_4px_18px_rgb(0,0,0,0.025)]">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 text-[15px] font-bold text-black">
                <ShieldCheck size={17} className="text-emerald-600" />
                可直接使用的人设
              </div>
              <p className="mt-1 text-[12px] text-gray-500">来自公开素材中可观察、可复核的表达模式。</p>
            </div>
            <button
              type="button"
              onClick={editingPublic ? savePublicEdit : beginPublicEdit}
              className="inline-flex items-center gap-1.5 rounded-lg border border-black/[0.08] px-3 py-2 text-[12px] font-semibold text-gray-700 transition hover:border-black/20 hover:bg-gray-50"
            >
              {editingPublic ? <Check size={14} /> : <Edit3 size={14} />}
              {editingPublic ? '完成编辑' : '编辑'}
            </button>
          </div>

          {editingPublic && publicDraft ? (
            <div className="mt-5 grid gap-4">
              <label className="grid gap-1.5 text-[12px] font-bold text-gray-500">
                身份摘要
                <textarea
                  value={publicDraft.summary}
                  onChange={(event) => setPublicDraft({ ...publicDraft, summary: event.target.value })}
                  rows={3}
                  className="resize-none rounded-lg border border-black/[0.08] bg-[#FAFAFC] px-3 py-2.5 text-[13px] font-medium leading-6 text-black outline-none focus:border-black/30"
                />
              </label>
              <label className="grid gap-1.5 text-[12px] font-bold text-gray-500">
                表达风格，每行一条
                <textarea
                  value={listText(publicDraft.style)}
                  onChange={(event) => setPublicDraft({ ...publicDraft, style: textList(event.target.value) })}
                  rows={4}
                  className="resize-none rounded-lg border border-black/[0.08] bg-[#FAFAFC] px-3 py-2.5 text-[13px] font-medium leading-6 text-black outline-none focus:border-black/30"
                />
              </label>
              <label className="grid gap-1.5 text-[12px] font-bold text-gray-500">
                边界，每行一条
                <textarea
                  value={listText(publicDraft.boundaries)}
                  onChange={(event) => setPublicDraft({ ...publicDraft, boundaries: textList(event.target.value) })}
                  rows={3}
                  className="resize-none rounded-lg border border-black/[0.08] bg-[#FAFAFC] px-3 py-2.5 text-[13px] font-medium leading-6 text-black outline-none focus:border-black/30"
                />
              </label>
            </div>
          ) : (
            <div className="mt-5 space-y-5">
              <div>
                <div className="text-[11px] font-bold text-gray-400">身份摘要</div>
                <p className="mt-1 text-[13px] font-medium leading-6 text-gray-800">{publicPersona.summary}</p>
              </div>
              <div>
                <div className="text-[11px] font-bold text-gray-400">表达风格</div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {publicPersona.style.map((item) => (
                    <span key={item} className="rounded-md bg-gray-100 px-2.5 py-1 text-[12px] font-medium text-gray-700">{item}</span>
                  ))}
                </div>
              </div>
              {!!publicPersona.boundaries.length && (
                <div>
                  <div className="text-[11px] font-bold text-gray-400">诚实边界</div>
                  <ul className="mt-2 space-y-1 text-[12px] leading-5 text-gray-600">
                    {publicPersona.boundaries.map((item) => <li key={item}>- {item}</li>)}
                  </ul>
                </div>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={() => setEvidenceExpanded((current) => !current)}
            className="mt-5 inline-flex items-center gap-1.5 text-[12px] font-semibold text-gray-500 transition hover:text-black"
          >
            <Eye size={14} />
            {evidenceExpanded ? '收起互动证据' : '查看互动证据'}
          </button>
          {evidenceExpanded && (
            <div className="mt-3 divide-y divide-black/[0.05] border-t border-black/[0.05]">
              {publicPersona.interactionPatterns.length ? publicPersona.interactionPatterns.map((item, index) => (
                <div key={`${item.triggerType}-${index}`} className="py-3 text-[12px] leading-5 text-gray-600">
                  <span className="font-bold text-gray-800">{item.relationshipType || '场景'}遇到{item.triggerType}</span>
                  <span>：{item.responseMode}</span>
                </div>
              )) : <div className="py-3 text-[12px] text-gray-400">暂无可展示的互动证据。</div>}
            </div>
          )}
        </section>

        <section className="mt-4 border-y border-black/[0.07] bg-white px-5 shadow-[0_4px_18px_rgb(0,0,0,0.025)]">
          <button
            type="button"
            onClick={() => setCandidatesExpanded((current) => !current)}
            className="flex w-full items-center justify-between gap-4 py-5 text-left"
          >
            <div>
              <div className="text-[15px] font-bold text-black">可选增强</div>
              <p className="mt-1 text-[12px] text-gray-500">日常人格推断默认不参与聊天，需要逐条确认。</p>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-[12px] font-bold text-gray-500">{summary?.acceptedCandidateCount || 0}/{summary?.candidateCount || 0}</span>
              {candidatesExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
            </div>
          </button>
          {candidatesExpanded && (
            <div className="space-y-3 border-t border-black/[0.06] py-4">
              {candidates.length ? candidates.map((candidate) => (
                <div key={candidate.candidate_id} className="rounded-lg border border-black/[0.07] bg-[#FAFAFC] p-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[13px] font-bold text-gray-900">{candidate.edited_trait || candidate.trait}</span>
                        <span className="rounded bg-white px-2 py-0.5 text-[11px] font-bold text-gray-500">{candidate.confidence || '中'}置信度</span>
                        {candidate.status !== 'pending' && (
                          <span className={`rounded px-2 py-0.5 text-[11px] font-bold ${candidate.status === 'accepted' ? 'bg-emerald-50 text-emerald-700' : 'bg-gray-200 text-gray-500'}`}>
                            {candidate.status === 'accepted' ? '已加入' : '已忽略'}
                          </span>
                        )}
                      </div>
                      {(candidate.reason || candidate.risk) && (
                        <p className="mt-2 text-[12px] leading-5 text-gray-500">
                          {candidate.reason}{candidate.risk ? ` 风险：${candidate.risk}` : ''}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => setCandidateStatus(candidate, 'accepted')}
                        className="inline-flex items-center gap-1 rounded-md bg-black px-2.5 py-1.5 text-[11px] font-bold text-white transition hover:bg-gray-800"
                      >
                        <Check size={12} />
                        加入人设
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingCandidateId(candidate.candidate_id);
                          setCandidateDraft(candidate.edited_trait || candidate.trait);
                        }}
                        className="inline-flex items-center gap-1 rounded-md border border-black/[0.08] bg-white px-2.5 py-1.5 text-[11px] font-bold text-gray-600 transition hover:border-black/20"
                      >
                        <Edit3 size={12} />
                        编辑后加入
                      </button>
                      <button
                        type="button"
                        onClick={() => setCandidateStatus(candidate, 'ignored')}
                        title="忽略候选"
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-black/[0.08] bg-white text-gray-400 transition hover:border-black/20 hover:text-black"
                      >
                        <X size={13} />
                      </button>
                    </div>
                  </div>
                  {editingCandidateId === candidate.candidate_id && (
                    <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                      <input
                        value={candidateDraft}
                        onChange={(event) => setCandidateDraft(event.target.value)}
                        className="min-w-0 flex-1 rounded-md border border-black/[0.1] bg-white px-3 py-2 text-[12px] font-medium outline-none focus:border-black/30"
                      />
                      <button
                        type="button"
                        onClick={() => setCandidateStatus(candidate, 'accepted', candidateDraft)}
                        className="rounded-md bg-black px-3 py-2 text-[11px] font-bold text-white"
                      >
                        确认加入
                      </button>
                    </div>
                  )}
                  {!!candidate.evidence?.length && (
                    <div className="mt-3 text-[11px] leading-5 text-gray-400">
                      证据：{candidate.evidence.join('；')}
                    </div>
                  )}
                </div>
              )) : <div className="py-3 text-[12px] text-gray-400">本次没有需要人工判断的日常人格候选。</div>}
            </div>
          )}
        </section>

        <section className="mt-4 border-y border-black/[0.07] bg-white px-5 shadow-[0_4px_18px_rgb(0,0,0,0.025)]">
          <button
            type="button"
            onClick={() => setSourceExpanded((current) => !current)}
            className="flex w-full items-center justify-between gap-4 py-5 text-left"
          >
            <div>
              <div className="flex items-center gap-2 text-[15px] font-bold text-black">
                <FileText size={16} />
                素材处理记录
              </div>
              <p className="mt-1 text-[12px] text-gray-500">查看口播、合说台词和其他角色如何被降权或排除。</p>
            </div>
            {sourceExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {sourceExpanded && (
            <div className="grid gap-px border-t border-black/[0.06] bg-black/[0.05] sm:grid-cols-3">
              {[
                ['自然互动', sourceTreatment?.naturalInteractionCount || 0],
                ['镜头表达', sourceTreatment?.cameraPresentationCount || 0],
                ['商业口播', sourceTreatment?.commercialReadCount || 0],
                ['合说台词', sourceTreatment?.coSpeechCount || 0],
                ['其他角色', sourceTreatment?.otherRoleCount || 0],
                ['转写噪声', sourceTreatment?.noiseCount || 0],
                ['严肃场景', sourceTreatment?.seriousSceneCount || 0],
              ].map(([label, value]) => (
                <div key={label} className="bg-white px-3 py-3">
                  <div className="text-[11px] font-medium text-gray-400">{label}</div>
                  <div className="mt-1 text-[18px] font-bold text-black">{value}</div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      <div className="sticky bottom-0 border-t border-black/[0.07] bg-white/95 px-6 py-3 backdrop-blur">
        <div className="mx-auto flex max-w-[980px] items-center justify-between gap-4">
          <p className="text-[12px] text-gray-500">
            未加入的日常人格候选不会进入长期人设。
          </p>
          <button
            type="button"
            onClick={saveReview}
            disabled={saving}
            className="inline-flex shrink-0 items-center gap-2 rounded-lg bg-black px-4 py-2.5 text-[12px] font-bold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Save size={15} />
            {saving ? '正在保存...' : run?.status === 'saved' ? '查看沉淀结果' : '保存并开始使用'}
          </button>
        </div>
      </div>
    </div>
  );
};
