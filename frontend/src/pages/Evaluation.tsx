import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CheckCircle2, ClipboardCheck, RefreshCw, Save, Sparkles } from 'lucide-react';
import { useAppContext } from '../store/AppContext';
import {
  ConversationMessageRecord,
  ConversationReviewDetail,
  PersonaDistillationRun,
  PersonaReplyEvaluation,
} from '../types';
import { api, postJson } from '../lib/api';

type EvaluationDraft = {
  rating: number;
  comment: string;
  suggestion: string;
  saved?: boolean;
  saving?: boolean;
};

type ReviewPair = {
  user?: ConversationMessageRecord;
  assistant: ConversationMessageRecord;
};

const ratingLabels: Record<number, string> = {
  1: '偏离',
  2: '不太像',
  3: '一般',
  4: '接近',
  5: '很像',
};

export const Evaluation: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { conversations, currentConversationId, setCurrentConversationId, refreshConversations } = useAppContext();

  const selectedConversationId = searchParams.get('conversation_id') || '';
  const [detail, setDetail] = useState<ConversationReviewDetail | null>(null);
  const [drafts, setDrafts] = useState<Record<string, EvaluationDraft>>({});
  const [isLoading, setIsLoading] = useState(false);
  const [isCreatingRun, setIsCreatingRun] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [actionMessage, setActionMessage] = useState('');

  useEffect(() => {
    refreshConversations().catch(() => {});
  }, []);

  useEffect(() => {
    if (selectedConversationId) return;
    const fallback = currentConversationId || conversations[0]?.conversation_id;
    if (fallback) {
      setSearchParams({ conversation_id: fallback }, { replace: true });
    }
  }, [selectedConversationId, currentConversationId, conversations, setSearchParams]);

  useEffect(() => {
    if (!selectedConversationId) return;
    let cancelled = false;
    setIsLoading(true);
    setErrorMessage('');
    api<ConversationReviewDetail>(`/api/evaluations/conversations/${encodeURIComponent(selectedConversationId)}`)
      .then((data) => {
        if (cancelled) return;
        const evaluationMap = new Map(data.evaluations.map((item) => [item.message_id, item]));
        const nextDrafts: Record<string, EvaluationDraft> = {};
        data.messages
          .filter((message) => message.role === 'assistant')
          .forEach((message) => {
            const evaluation = evaluationMap.get(message.message_id);
            nextDrafts[message.message_id] = {
              rating: evaluation?.rating || 0,
              comment: evaluation?.comment || '',
              suggestion: evaluation?.suggestion || '',
              saved: !!evaluation,
            };
          });
        setDetail(data);
        setDrafts(nextDrafts);
        setCurrentConversationId(data.conversation.conversation_id);
      })
      .catch((error) => {
        if (cancelled) return;
        setDetail(null);
        setDrafts({});
        setErrorMessage(error instanceof Error ? error.message : '读取评测对话失败');
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedConversationId, setCurrentConversationId]);

  const reviewPairs = useMemo<ReviewPair[]>(() => {
    if (!detail) return [];
    const pairs: ReviewPair[] = [];
    let lastUser: ConversationMessageRecord | undefined;
    detail.messages.forEach((message) => {
      if (message.role === 'user') {
        lastUser = message;
        return;
      }
      if (message.role === 'assistant') {
        pairs.push({ user: lastUser, assistant: message });
      }
    });
    return pairs;
  }, [detail]);

  const evaluationMap = useMemo(() => new Map((detail?.evaluations || []).map((item) => [item.message_id, item])), [detail]);

  const savedEvaluations = detail?.evaluations || [];
  const averageRating = savedEvaluations.length
    ? (savedEvaluations.reduce((sum, item) => sum + item.rating, 0) / savedEvaluations.length).toFixed(1)
    : '0.0';

  const updateDraft = (messageId: string, patch: Partial<EvaluationDraft>) => {
    setDrafts((current) => ({
      ...current,
      [messageId]: {
        rating: 0,
        comment: '',
        suggestion: '',
        ...current[messageId],
        ...patch,
        saved: false,
      },
    }));
  };

  const saveEvaluation = async (messageId: string) => {
    if (!detail) return;
    const draft = drafts[messageId];
    if (!draft?.rating) {
      setErrorMessage('请先给这条回复选择 1-5 分。');
      return;
    }
    setErrorMessage('');
    setActionMessage('');
    setDrafts((current) => ({
      ...current,
      [messageId]: { ...current[messageId], saving: true },
    }));
    try {
      const saved = await postJson<PersonaReplyEvaluation>('/api/evaluations/replies', {
        conversation_id: detail.conversation.conversation_id,
        message_id: messageId,
        rating: draft.rating,
        comment: draft.comment.trim(),
        suggestion: draft.suggestion.trim(),
      });
      setDetail((current) => {
        if (!current) return current;
        const nextEvaluations = [
          ...current.evaluations.filter((item) => item.message_id !== saved.message_id),
          saved,
        ].sort((a, b) => a.created_at.localeCompare(b.created_at));
        return { ...current, evaluations: nextEvaluations };
      });
      setDrafts((current) => ({
        ...current,
        [messageId]: {
          rating: saved.rating,
          comment: saved.comment,
          suggestion: saved.suggestion,
          saved: true,
          saving: false,
        },
      }));
      setActionMessage('评测已保存，可以继续评下一条。');
    } catch (error) {
      setDrafts((current) => ({
        ...current,
        [messageId]: { ...current[messageId], saving: false },
      }));
      setErrorMessage(error instanceof Error ? error.message : '保存评测失败');
    }
  };

  const createDistillationResult = async () => {
    if (!detail || isCreatingRun) return;
    if (savedEvaluations.length === 0) {
      setErrorMessage('请至少保存一条回复评测，再生成沉淀结果。');
      return;
    }
    setIsCreatingRun(true);
    setErrorMessage('');
    setActionMessage('');
    try {
      const run = await postJson<PersonaDistillationRun>('/api/evaluations/consolidate', {
        conversation_id: detail.conversation.conversation_id,
      });
      navigate(`/evaluation/results/${encodeURIComponent(run.run_id)}`);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : '生成评测沉淀结果失败');
    } finally {
      setIsCreatingRun(false);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto bg-[#FAFAFC] p-6 lg:p-8 relative z-10">
      <div className="max-w-[1040px] mx-auto min-h-full flex flex-col gap-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between border-b border-black/[0.04] pb-4">
          <div>
            <h1 className="text-[24px] font-bold tracking-tight text-black">评测</h1>
            <p className="text-[13px] text-gray-500 mt-1.5 max-w-2xl leading-relaxed font-medium">
              这里专门给每轮 AI 回复打分、写建议。保存后的评测会参与后面的沉淀整理，经过人工审核后再进入人设库。
            </p>
          </div>
          <button
            onClick={createDistillationResult}
            disabled={isCreatingRun || savedEvaluations.length === 0 || !detail}
            className="inline-flex items-center justify-center gap-2 rounded-[14px] bg-black px-5 py-3 text-[13px] font-semibold text-white shadow-[0_8px_30px_rgb(0,0,0,0.08)] transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isCreatingRun ? <RefreshCw size={15} className="animate-spin" /> : <Sparkles size={15} />}
            {isCreatingRun ? '正在生成...' : '生成沉淀结果'}
          </button>
        </div>

        {(errorMessage || actionMessage) && (
          <div
            className={`rounded-[14px] border px-4 py-3 text-[13px] font-medium ${
              errorMessage ? 'border-red-100 bg-red-50 text-red-700' : 'border-emerald-100 bg-emerald-50 text-emerald-700'
            }`}
          >
            {errorMessage || actionMessage}
          </div>
        )}

        {!selectedConversationId && !isLoading && (
          <div className="flex-1 rounded-[24px] border border-black/[0.06] bg-white p-10 text-center shadow-sm">
            <ClipboardCheck size={30} className="mx-auto text-gray-300 mb-3" />
            <p className="text-[14px] font-semibold text-gray-700">还没有可评测的对话</p>
            <p className="text-[13px] text-gray-400 mt-2">先去对话页聊几轮，再回来评分。</p>
          </div>
        )}

        {detail && (
          <div className="grid grid-cols-1 lg:grid-cols-[1fr_260px] gap-5 items-start">
            <div className="space-y-4">
              {isLoading && (
                <div className="rounded-[20px] bg-white border border-black/[0.06] p-5 text-[13px] text-gray-400">
                  正在读取对话记录...
                </div>
              )}

              {reviewPairs.length === 0 && !isLoading && (
                <div className="rounded-[24px] border border-black/[0.06] bg-white p-8 text-center shadow-sm">
                  <p className="text-[14px] font-semibold text-gray-700">这条对话里还没有 AI 回复</p>
                  <p className="text-[13px] text-gray-400 mt-2">完成一轮对话后，这里会出现可评分的回复。</p>
                </div>
              )}

              {reviewPairs.map((pair, index) => {
                const draft = drafts[pair.assistant.message_id] || { rating: 0, comment: '', suggestion: '' };
                const saved = evaluationMap.get(pair.assistant.message_id);
                return (
                  <section
                    key={pair.assistant.message_id}
                    className="rounded-[24px] border border-black/[0.06] bg-white p-5 shadow-[0_8px_30px_rgb(0,0,0,0.03)]"
                  >
                    <div className="flex items-center justify-between gap-3 mb-4">
                      <div className="text-[13px] font-bold text-black">第 {index + 1} 轮回复</div>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                          saved ? 'bg-emerald-50 text-emerald-600' : 'bg-gray-100 text-gray-400'
                        }`}
                      >
                        {saved && <CheckCircle2 size={12} />}
                        {saved ? '已保存' : '待评分'}
                      </span>
                    </div>

                    {pair.user && (
                      <div className="mb-3 rounded-2xl bg-[#F6F8FB] border border-black/[0.04] px-4 py-3">
                        <div className="text-[11px] font-semibold text-gray-400 mb-1">用户输入</div>
                        <p className="text-[13px] leading-relaxed text-gray-700 whitespace-pre-wrap">{pair.user.content}</p>
                      </div>
                    )}

                    <div className="rounded-2xl bg-white border border-black/[0.05] px-4 py-3 shadow-sm">
                      <div className="text-[11px] font-semibold text-gray-400 mb-1">AI 回复</div>
                      <p className="text-[13px] leading-relaxed text-gray-800 whitespace-pre-wrap">{pair.assistant.content}</p>
                    </div>

                    <div className="mt-4 rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                      <div className="flex flex-wrap items-center gap-2 mb-4">
                        <span className="text-[12px] font-semibold text-gray-600 mr-1">相似度评分</span>
                        {[1, 2, 3, 4, 5].map((score) => (
                          <button
                            key={score}
                            onClick={() => updateDraft(pair.assistant.message_id, { rating: score })}
                            className={`h-8 min-w-11 rounded-full px-3 text-[12px] font-semibold transition ${
                              draft.rating === score
                                ? 'bg-black text-white shadow-sm'
                                : 'bg-white text-gray-500 border border-black/[0.06] hover:bg-gray-50'
                            }`}
                          >
                            {score}
                          </button>
                        ))}
                        {draft.rating > 0 && <span className="text-[12px] text-gray-400">{ratingLabels[draft.rating]}</span>}
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <label className="space-y-2">
                          <span className="text-[12px] font-semibold text-gray-600">评语</span>
                          <textarea
                            value={draft.comment}
                            onChange={(event) => updateDraft(pair.assistant.message_id, { comment: event.target.value })}
                            placeholder="这轮像不像、哪里像、哪里不够像，直接写你的判断。"
                            rows={3}
                            className="w-full resize-none rounded-[15px] border border-black/[0.05] bg-white px-3 py-2.5 text-[13px] leading-relaxed outline-none transition focus:border-black focus:ring-2 focus:ring-black/[0.04] placeholder:text-gray-300"
                          />
                        </label>
                        <label className="space-y-2">
                          <span className="text-[12px] font-semibold text-gray-600">建议</span>
                          <textarea
                            value={draft.suggestion}
                            onChange={(event) => updateDraft(pair.assistant.message_id, { suggestion: event.target.value })}
                            placeholder="比如：回复再短一点、先反问再解释、少讲大道理。"
                            rows={3}
                            className="w-full resize-none rounded-[15px] border border-black/[0.05] bg-white px-3 py-2.5 text-[13px] leading-relaxed outline-none transition focus:border-black focus:ring-2 focus:ring-black/[0.04] placeholder:text-gray-300"
                          />
                        </label>
                      </div>

                      <div className="mt-4 flex justify-end">
                        <button
                          onClick={() => saveEvaluation(pair.assistant.message_id)}
                          disabled={draft.saving}
                          className="inline-flex items-center gap-2 rounded-[13px] bg-black px-4 py-2.5 text-[13px] font-semibold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {draft.saving ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
                          {draft.saving ? '保存中...' : '保存评测'}
                        </button>
                      </div>
                    </div>
                  </section>
                );
              })}
            </div>

            <aside className="rounded-[24px] border border-black/[0.06] bg-white p-5 shadow-sm sticky top-6">
              <div className="text-[13px] font-bold text-black mb-4">评测概览</div>
              <div className="space-y-3">
                <div className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                  <div className="text-[11px] text-gray-400 font-semibold">已评回复</div>
                  <div className="mt-1 text-[20px] font-bold text-black">
                    {savedEvaluations.length}/{reviewPairs.length}
                  </div>
                </div>
                <div className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                  <div className="text-[11px] text-gray-400 font-semibold">平均评分</div>
                  <div className="mt-1 text-[20px] font-bold text-black">{averageRating}</div>
                </div>
                <div className="rounded-2xl bg-[#FAFAFC] border border-black/[0.04] p-4">
                  <div className="text-[11px] text-gray-400 font-semibold">当前对话</div>
                  <div className="mt-1 text-[12px] leading-relaxed text-gray-600 break-all">
                    {detail.conversation.conversation_id}
                  </div>
                </div>
              </div>
              <p className="mt-4 text-[12px] leading-relaxed text-gray-400">
                只有保存过的评测会进入沉淀任务。生成后会跳转到二级页面，审核确认后才会写入人设库。
              </p>
            </aside>
          </div>
        )}
      </div>
    </div>
  );
};
