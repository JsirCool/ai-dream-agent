import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, CheckCircle2, RefreshCw, Save, Sparkles } from 'lucide-react';
import { useAppContext } from '../store/AppContext';
import { PersonaDistillationRun, PersonaSourceChunk } from '../types';
import { api, postJson } from '../lib/api';

const terminalStatuses = new Set(['review_ready', 'saved', 'failed']);

const statusText: Record<string, string> = {
  queued: '排队中',
  extracting: '整理评测',
  synthesizing: '生成沉淀',
  review_ready: '待审核',
  saved: '已写入人设库',
  failed: '失败',
};

const sourceTypeText: Record<string, string> = {
  review_reply: '评测回复',
  profile: '资料',
  target_dialogue: '目标对话',
  trigger_response: '触发回应',
  dialogue: '对话',
  consolidation_summary: '汇总',
  consolidation_memory: '记忆',
};

export const EvaluationResult: React.FC = () => {
  const { runId = '' } = useParams();
  const navigate = useNavigate();
  const { setPersonaResult, setPersonaInsights } = useAppContext();

  const [run, setRun] = useState<PersonaDistillationRun | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [isConfirming, setIsConfirming] = useState(false);
  const [actionMessage, setActionMessage] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    const poll = async () => {
      setIsLoading(true);
      setLoadError('');
      while (!cancelled) {
        try {
          const data = await api<PersonaDistillationRun>(`/api/persona/distillation-runs/${encodeURIComponent(runId)}`);
          if (cancelled) return;
          setRun(data);
          if (terminalStatuses.has(data.status)) break;
          await new Promise((resolve) => window.setTimeout(resolve, 1500));
        } catch (error) {
          if (cancelled) return;
          setLoadError(error instanceof Error ? error.message : '读取评测沉淀结果失败');
          break;
        }
      }
      if (!cancelled) setIsLoading(false);
    };
    poll();
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const conversationId = String(run?.stage_detail?.conversation_id || '');
  const personaResult = run?.persona_result || null;
  const personaInsights = run?.persona_insights || null;
  const sourceChunks = run?.source_chunks || [];
  const reviewChunks = useMemo(
    () => sourceChunks.filter((chunk) => chunk.source_type === 'review_reply'),
    [sourceChunks],
  );
  const reviewStats = useMemo(() => {
    const ratings = reviewChunks
      .map((chunk) => Number(chunk.extraction?.review?.rating || 0))
      .filter((rating) => rating > 0);
    return {
      count: ratings.length,
      average: ratings.length ? (ratings.reduce((sum, rating) => sum + rating, 0) / ratings.length).toFixed(1) : '0.0',
    };
  }, [reviewChunks]);

  const confirmRun = async () => {
    if (!run || run.status !== 'review_ready') return;
    setIsConfirming(true);
    setActionError('');
    setActionMessage('');
    try {
      const confirmed = await postJson<PersonaDistillationRun>(
        `/api/persona/distillation-runs/${encodeURIComponent(run.run_id)}/confirm`,
        {},
      );
      setRun(confirmed);
      if (confirmed.persona_result) setPersonaResult(confirmed.persona_result);
      if (confirmed.persona_insights) setPersonaInsights(confirmed.persona_insights);
      setActionMessage('已写入人设库，后续聊天会使用这次评测沉淀结果。');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : '写入人设库失败');
    } finally {
      setIsConfirming(false);
    }
  };

  const backToEvaluation = () => {
    if (conversationId) {
      navigate(`/evaluation?conversation_id=${encodeURIComponent(conversationId)}`);
      return;
    }
    navigate('/evaluation');
  };

  if (isLoading && !run) {
    return (
      <div className="flex-1 flex items-center justify-center bg-[#FAFAFC]">
        <div className="text-[14px] text-gray-400 font-medium">正在读取评测沉淀结果...</div>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-[#FAFAFC] gap-4">
        <p className="text-[14px] text-red-500 font-medium">{loadError || '评测沉淀结果不存在'}</p>
        <button onClick={backToEvaluation} className="rounded-xl bg-black px-4 py-2 text-[13px] font-semibold text-white">
          返回评测
        </button>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto bg-[#FAFAFC] p-6 lg:p-8 relative z-10">
      <div className="max-w-[1040px] mx-auto space-y-6">
        <div>
          <button
            onClick={backToEvaluation}
            className="inline-flex items-center gap-2 text-[13px] font-semibold text-gray-500 hover:text-black transition-colors mb-5"
          >
            <span className="w-8 h-8 rounded-full bg-white border border-black/[0.04] shadow-sm flex items-center justify-center">
              <ArrowLeft size={15} />
            </span>
            返回评测
          </button>

          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between border-b border-black/[0.04] pb-5">
            <div>
              <h1 className="text-[24px] font-bold tracking-tight text-black">评测沉淀结果</h1>
              <p className="text-[13px] text-gray-500 mt-1.5 max-w-2xl leading-relaxed font-medium">
                这里展示人工打分和建议生成的人设修订结果。确认后才会写入当前人设库。
              </p>
            </div>
            {run.status === 'review_ready' && (
              <button
                onClick={confirmRun}
                disabled={isConfirming}
                className="inline-flex items-center justify-center gap-2 rounded-[14px] bg-black px-5 py-3 text-[13px] font-semibold text-white shadow-[0_8px_30px_rgb(0,0,0,0.08)] transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isConfirming ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
                {isConfirming ? '写入中...' : '确认写入人设'}
              </button>
            )}
          </div>
        </div>

        {(actionMessage || actionError || loadError) && (
          <div
            className={`rounded-[14px] border px-4 py-3 text-[13px] font-medium ${
              actionError || loadError
                ? 'border-red-100 bg-red-50 text-red-700'
                : 'border-emerald-100 bg-emerald-50 text-emerald-700'
            }`}
          >
            {actionError || loadError || actionMessage}
          </div>
        )}

        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Metric label="任务状态" value={statusText[run.status] || run.status} />
          <Metric label="进度" value={`${run.progress}%`} />
          <Metric label="评测回复" value={String(reviewStats.count || run.stage_detail?.evaluation_count || 0)} />
          <Metric label="平均评分" value={reviewStats.average} />
        </div>

        {!terminalStatuses.has(run.status) && (
          <div className="rounded-[20px] bg-white border border-black/[0.06] p-5 shadow-sm">
            <div className="flex items-center justify-between gap-3 text-[13px] font-medium text-gray-500 mb-3">
              <span>{run.stage_detail?.message || '正在生成评测沉淀结果...'}</span>
              <RefreshCw size={15} className="animate-spin text-gray-400" />
            </div>
            <div className="h-1.5 rounded-full bg-gray-100 overflow-hidden">
              <div className="h-full rounded-full bg-black transition-all duration-500" style={{ width: `${Math.max(4, run.progress)}%` }} />
            </div>
          </div>
        )}

        {run.status === 'failed' && (
          <div className="rounded-[20px] bg-red-50 border border-red-100 p-5 text-[13px] text-red-700 font-medium">
            {run.error_message || '评测沉淀任务失败，请返回评测页重新生成。'}
          </div>
        )}

        {personaResult && (
          <section className="rounded-[24px] bg-white border border-black/[0.06] p-6 shadow-sm">
            <div className="flex items-center gap-2 mb-5">
              <Sparkles size={18} className="text-black" />
              <h2 className="text-[18px] font-bold text-black">人设修订预览</h2>
            </div>

            <div className="space-y-5">
              <Block title="身份摘要">
                <p className="text-[13px] leading-relaxed text-gray-800 whitespace-pre-wrap">{personaResult.identity}</p>
              </Block>

              <Block title="性格与表达特征">
                <ChipList items={[...personaResult.character, ...personaResult.style]} />
              </Block>

              <Block title="触发回应模式">
                <div className="space-y-3">
                  {(personaResult.interactionPatterns || []).slice(0, 5).map((item, index) => (
                    <div key={`${item.triggerType}-${index}`} className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                      <div className="text-[13px] font-semibold text-gray-800">{item.triggerType || item.relationshipType || '回应模式'}</div>
                      <div className="mt-1 text-[12px] leading-relaxed text-gray-500">{item.responseMode}</div>
                    </div>
                  ))}
                </div>
              </Block>

              {personaInsights && (
                <Block title="记忆与风格沉淀">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {(personaInsights.memoryIndex || []).slice(0, 6).map((item, index) => (
                      <div key={`${item.category}-${index}`} className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                        <div className="text-[13px] font-semibold text-gray-800">{item.category}</div>
                        <div className="mt-1 text-[12px] leading-relaxed text-gray-500">{item.sourceSummary}</div>
                      </div>
                    ))}
                  </div>
                </Block>
              )}
            </div>
          </section>
        )}

        <section className="rounded-[24px] bg-white border border-black/[0.06] p-6 shadow-sm">
          <div className="flex items-center justify-between gap-3 mb-5">
            <h2 className="text-[18px] font-bold text-black">评测来源</h2>
            <span className="text-[12px] font-medium text-gray-400">{sourceChunks.length} 个片段</span>
          </div>
          <div className="space-y-3">
            {sourceChunks.map((chunk) => (
              <SourceChunkCard key={chunk.chunk_id} chunk={chunk} />
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};

const Metric: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="rounded-2xl bg-white border border-black/[0.06] p-4 shadow-sm">
    <div className="text-[12px] text-gray-400 font-medium">{label}</div>
    <div className="text-[17px] text-black font-semibold mt-1 truncate">{value}</div>
  </div>
);

const Block: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div>
    <h3 className="text-[13px] font-bold text-gray-400 mb-2">{title}</h3>
    {children}
  </div>
);

const ChipList: React.FC<{ items: string[] }> = ({ items }) => (
  <div className="flex flex-wrap gap-2">
    {items.slice(0, 12).map((item, index) => (
      <span
        key={`${item}-${index}`}
        className="rounded-full bg-[#FAFAFC] border border-black/[0.04] px-3 py-1.5 text-[12px] font-semibold text-gray-700"
      >
        {item}
      </span>
    ))}
  </div>
);

const SourceChunkCard: React.FC<{ chunk: PersonaSourceChunk }> = ({ chunk }) => {
  const review = chunk.extraction?.review;
  return (
    <div className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <div className="text-[13px] font-semibold text-gray-800">
          {sourceTypeText[chunk.source_type] || chunk.source_type} #{chunk.chunk_no}
        </div>
        <span className="inline-flex items-center gap-1 rounded-full bg-white border border-black/[0.04] px-2.5 py-1 text-[11px] font-semibold text-gray-500">
          <CheckCircle2 size={12} />
          {chunk.status}
        </span>
      </div>
      {review ? (
        <div className="space-y-2 text-[12px] leading-relaxed text-gray-600">
          <p>
            <span className="font-semibold text-gray-800">评分：</span>
            {review.rating}/5
          </p>
          {review.comment && (
            <p>
              <span className="font-semibold text-gray-800">评语：</span>
              {review.comment}
            </p>
          )}
          {review.suggestion && (
            <p>
              <span className="font-semibold text-gray-800">建议：</span>
              {review.suggestion}
            </p>
          )}
        </div>
      ) : (
        <p className="text-[12px] leading-relaxed text-gray-500 whitespace-pre-wrap">{chunk.content}</p>
      )}
    </div>
  );
};
