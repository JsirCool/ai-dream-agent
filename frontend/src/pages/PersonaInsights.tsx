import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAppContext } from '../store/AppContext';
import { ArrowLeft, BookOpen, MessageCircle, BrainCircuit, RefreshCw, Save, Sparkles } from 'lucide-react';
import { api, postJson } from '../lib/api';
import { PersonaDistillationRun, PersonaInsightsDetail } from '../types';

export const PersonaInsights: React.FC = () => {
  const navigate = useNavigate();
  const { personaInsights, setPersonaInsights } = useAppContext();
  const [insightsData, setInsightsData] = useState<PersonaInsightsDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [isConsolidating, setIsConsolidating] = useState(false);
  const [actionMessage, setActionMessage] = useState('');
  const [actionError, setActionError] = useState('');
  const [activeRun, setActiveRun] = useState<PersonaDistillationRun | null>(null);

  const mergeRunIntoInsights = (run: PersonaDistillationRun, base?: PersonaInsightsDetail | null): PersonaInsightsDetail => ({
    languageStyle: run.persona_insights?.languageStyle || base?.languageStyle || {
      tone: [],
      patterns: [],
      emotions: [],
      rhythm: '',
      forbidden: [],
      sentenceFingerprint: {
        avgSentenceLength: '',
        questionRatio: '',
        analogyDensity: '',
        firstPersonUsage: '',
        certaintyLevel: '',
        transitionHabits: '',
      },
      signaturePhrases: [],
      styleTags: [],
    },
    memoryIndex: run.persona_insights?.memoryIndex || base?.memoryIndex || [],
    baseMemory: run.persona_insights?.baseMemory || base?.baseMemory || {
      background: '',
      domain: '',
      values: [],
      commonTopics: [],
      interactionStyle: '',
    },
    distillationMethod: run.persona_insights?.distillationMethod || base?.distillationMethod,
    qualityChecklist: run.persona_insights?.qualityChecklist || base?.qualityChecklist,
    persona_result: run.persona_result || base?.persona_result,
    latestRun: run,
    sourceChunks: run.source_chunks || [],
  });

  const refreshInsights = async () => {
    const data = await api<PersonaInsightsDetail>('/api/persona/insights');
    setInsightsData(data);
    setPersonaInsights(data);
    setActiveRun(data.latestRun || null);
    return data;
  };

  const pollConsolidationRun = async (runId: string) => {
    while (true) {
      await new Promise((resolve) => window.setTimeout(resolve, 1500));
      const run = await api<PersonaDistillationRun>(`/api/persona/distillation-runs/${runId}`);
      setActiveRun(run);
      setInsightsData((current) => mergeRunIntoInsights(run, current));
      if (run.persona_insights) setPersonaInsights(mergeRunIntoInsights(run, insightsData));
      if (run.status === 'review_ready') {
        setIsConsolidating(false);
        setActionMessage('统一人设预览已生成，确认后会写入当前人设和记忆库。');
        return run;
      }
      if (run.status === 'failed') {
        setIsConsolidating(false);
        setActionError(run.error_message || '全局整理失败，请检查模型配置后重试。');
        return run;
      }
    }
  };

  const handleConsolidate = async () => {
    setIsConsolidating(true);
    setActionError('');
    setActionMessage('');
    try {
      const run = await postJson<PersonaDistillationRun>('/api/persona/consolidate', {});
      setActiveRun(run);
      setInsightsData((current) => mergeRunIntoInsights(run, current));
      if (run.status === 'review_ready' || run.status === 'failed') {
        setIsConsolidating(false);
        if (run.status === 'review_ready') {
          setActionMessage('统一人设预览已生成，确认后会写入当前人设和记忆库。');
        } else {
          setActionError(run.error_message || '全局整理失败，请检查模型配置后重试。');
        }
        return;
      }
      await pollConsolidationRun(run.run_id);
    } catch (error) {
      setIsConsolidating(false);
      setActionError(error instanceof Error ? error.message : '全局整理失败，请稍后再试。');
    }
  };

  const handleConfirmRun = async () => {
    const run = activeRun || insightsData?.latestRun;
    if (!run || run.status !== 'review_ready') return;
    setActionError('');
    setActionMessage('');
    try {
      const confirmed = await postJson<PersonaDistillationRun>(
        `/api/persona/distillation-runs/${run.run_id}/confirm`,
        {}
      );
      setActiveRun(confirmed);
      setInsightsData((current) => mergeRunIntoInsights(confirmed, current));
      setActionMessage('统一人设已应用，后续聊天会使用新的整理结果。');
      await refreshInsights();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : '应用统一人设失败，请稍后再试。');
    }
  };

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    api<PersonaInsightsDetail>('/api/persona/insights')
      .then((data) => {
        if (cancelled) return;
        setInsightsData(data);
        setPersonaInsights(data);
        setActiveRun(data.latestRun || null);
        setLoadError('');
      })
      .catch((error) => {
        if (cancelled) return;
        setLoadError(error instanceof Error ? error.message : '读取人设沉淀失败。');
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const currentInsights = insightsData || personaInsights;

  if (isLoading) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-transparent z-10">
        <p className="text-text-sub mb-4 text-[15px]">正在读取人设沉淀结果……</p>
      </div>
    );
  }

  if (!currentInsights) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-transparent z-10">
        <p className="text-text-sub mb-4 text-[15px]">{loadError || '暂无人设沉淀结果，请先生成并保存人设。'}</p>
        <button
          onClick={() => navigate('/persona')}
          className="px-5 py-2.5 rounded-xl bg-primary text-white text-[14px] font-medium"
        >
          返回人设页
        </button>
      </div>
    );
  }

  const { languageStyle, memoryIndex, baseMemory } = currentInsights;
  const personaResult = currentInsights.persona_result || currentInsights.latestRun?.persona_result || null;
  const interactionPatterns = personaResult?.interactionPatterns || [];
  const latestRun = activeRun || currentInsights.latestRun;
  const sourceChunks = currentInsights.sourceChunks || latestRun?.source_chunks || [];
  const statusText: Record<string, string> = {
    queued: '排队中',
    extracting: '提取中',
    synthesizing: '综合中',
    review_ready: '待确认',
    saved: '已保存',
    failed: '失败',
    extracted: '已提取',
    pending: '待处理',
  };

  return (
    <div className="flex-1 overflow-y-auto bg-[#FAFAFC] p-10 lg:p-14 relative z-10">
      <div className="max-w-[1000px] mx-auto space-y-12">
        
        {/* Header */}
        <div>
          <button
            onClick={() => navigate('/persona')}
            className="flex items-center gap-2 text-[14px] font-semibold text-gray-500 hover:text-black transition-colors mb-8 group"
          >
            <span className="w-8 h-8 rounded-full bg-white border border-black/[0.04] shadow-sm flex items-center justify-center group-hover:bg-gray-50 transition-colors">
              <ArrowLeft size={16} />
            </span>
            返回人设页
          </button>
          <h1 className="text-[28px] font-bold tracking-tight text-black">人设沉淀结果</h1>
          <p className="text-[15px] font-medium text-gray-500 mt-2 leading-relaxed">
            这里展示 AI 对博主语言风格、Memory Index 和基础记忆库的整理结果。
          </p>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button
              onClick={handleConsolidate}
              disabled={isConsolidating}
              className="inline-flex items-center gap-2 rounded-2xl bg-black px-4 py-2.5 text-[13px] font-semibold text-white shadow-[0_8px_24px_rgb(0,0,0,0.08)] transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isConsolidating ? <RefreshCw size={15} className="animate-spin" /> : <Sparkles size={15} />}
              {isConsolidating ? '正在全局整理...' : '全局汇总整理'}
            </button>
            {latestRun?.status === 'review_ready' && (
              <button
                onClick={handleConfirmRun}
                className="inline-flex items-center gap-2 rounded-2xl border border-black/[0.08] bg-white px-4 py-2.5 text-[13px] font-semibold text-black shadow-sm transition hover:bg-gray-50"
              >
                <Save size={15} />
                应用统一人设
              </button>
            )}
          </div>
          {(actionMessage || actionError || isConsolidating) && (
            <div className={`mt-3 rounded-2xl border px-4 py-3 text-[13px] font-medium ${
              actionError
                ? 'border-red-100 bg-red-50 text-red-600'
                : 'border-black/[0.04] bg-white text-gray-500'
            }`}>
              {actionError || actionMessage || latestRun?.stage_detail?.message || '正在整理多批人设结果。'}
            </div>
          )}
          {latestRun && (
            <div className="mt-5 grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="bg-white border border-black/[0.06] rounded-2xl p-4 shadow-sm">
                <div className="text-[12px] text-gray-400 font-medium">任务状态</div>
                <div className="text-[14px] text-black font-semibold mt-1">{statusText[latestRun.status] || latestRun.status}</div>
              </div>
              <div className="bg-white border border-black/[0.06] rounded-2xl p-4 shadow-sm">
                <div className="text-[12px] text-gray-400 font-medium">语料片段</div>
                <div className="text-[14px] text-black font-semibold mt-1">{latestRun.chunk_count}</div>
              </div>
              <div className="bg-white border border-black/[0.06] rounded-2xl p-4 shadow-sm">
                <div className="text-[12px] text-gray-400 font-medium">语料字数</div>
                <div className="text-[14px] text-black font-semibold mt-1">{latestRun.source_chars}</div>
              </div>
              <div className="bg-white border border-black/[0.06] rounded-2xl p-4 shadow-sm">
                <div className="text-[12px] text-gray-400 font-medium">使用模型</div>
                <div className="text-[14px] text-black font-semibold mt-1 truncate">{latestRun.model.name || '未记录'}</div>
              </div>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
          
          {/* Language Style */}
          <div className="bg-white border border-black/[0.06] rounded-[24px] p-8 shadow-[0_8px_30px_rgb(0,0,0,0.04)] flex flex-col gap-8 md:col-span-2 lg:col-span-1">
            <h2 className="text-[18px] font-bold text-black flex items-center gap-3">
              <div className="w-10 h-10 rounded-2xl bg-[#F5F5F7] flex items-center justify-center border border-black/[0.04]">
                <MessageCircle size={18} className="text-black" />
              </div>
              语言风格
            </h2>
            
            <div className="space-y-5">
              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">语气特点</div>
                <div className="flex flex-wrap gap-2">
                  {languageStyle.tone.map((t, i) => (
                    <span key={i} className="px-3 py-1 bg-gray-100 text-text-main rounded-full text-[13px]">{t}</span>
                  ))}
                </div>
              </div>
              
              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">常用句式</div>
                <ul className="text-[14px] text-text-main space-y-1.5 list-disc ml-4 marker:text-border-light">
                  {languageStyle.patterns.map((p, i) => <li key={i}>{p}</li>)}
                </ul>
              </div>

              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">情绪表达</div>
                <div className="text-[14px] text-text-main">{languageStyle.emotions.join(' · ')}</div>
              </div>

              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">内容节奏</div>
                <div className="text-[14px] text-text-main">{languageStyle.rhythm}</div>
              </div>

              <div className="space-y-2 p-4 bg-gray-50 border border-gray-200 rounded-xl">
                <div className="text-[13px] text-text-main font-medium mb-1">禁忌表达</div>
                <ul className="text-[14px] text-text-sub space-y-1.5 list-disc ml-4">
                  {languageStyle.forbidden.map((f, i) => <li key={i}>{f}</li>)}
                </ul>
              </div>
            </div>
          </div>

          {/* Base Memory */}
          <div className="bg-white border border-border-light rounded-[24px] p-8 shadow-sm flex flex-col gap-6 md:col-span-2 lg:col-span-1">
            <h2 className="text-[18px] font-semibold text-text-main flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-full bg-gray-50 flex items-center justify-center border border-border-light">
                <BookOpen size={16} className="text-text-main" />
              </div>
              基础记忆库
            </h2>
            
            <div className="space-y-5">
              <div className="space-y-1.5">
                <div className="text-[13px] text-text-sub font-medium">人物背景</div>
                <div className="text-[14px] text-text-main leading-relaxed">{baseMemory.background}</div>
              </div>

              <div className="space-y-1.5">
                <div className="text-[13px] text-text-sub font-medium">内容领域</div>
                <div className="text-[14px] text-text-main">{baseMemory.domain}</div>
              </div>

              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">价值观</div>
                <div className="flex flex-wrap gap-2">
                  {baseMemory.values.map((v, i) => (
                    <span key={i} className="px-3 py-1 bg-gray-100 text-text-main rounded-md text-[13px]">{v}</span>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <div className="text-[13px] text-text-sub font-medium">常见话题</div>
                <ul className="text-[14px] text-text-main space-y-1 list-disc ml-4 marker:text-border-light">
                  {baseMemory.commonTopics.map((t, i) => <li key={i}>{t}</li>)}
                </ul>
              </div>

              <div className="space-y-1.5">
                <div className="text-[13px] text-text-sub font-medium">与粉丝互动方式</div>
                <div className="text-[14px] text-text-main leading-relaxed">{baseMemory.interactionStyle}</div>
              </div>
            </div>
          </div>

          {/* Memory Index */}
          <div className="bg-white border border-border-light rounded-[24px] p-8 shadow-sm md:col-span-2 gap-6 flex flex-col">
            <h2 className="text-[18px] font-semibold text-text-main flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-full bg-gray-50 flex items-center justify-center border border-border-light">
                <BrainCircuit size={16} className="text-text-main" />
              </div>
              Memory Index
            </h2>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {memoryIndex.map((mem, i) => (
                <div key={i} className="p-5 border border-border-light rounded-2xl bg-white hover:bg-gray-50 transition-colors shadow-sm">
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-[14px] font-medium text-text-main">{mem.category}</span>
                    <span className={`text-[11px] px-2.5 py-0.5 rounded-full font-medium ${
                      mem.importance === 'High' ? 'bg-gray-200 text-text-main' :
                      mem.importance === 'Medium' ? 'bg-gray-100 text-text-sub' :
                      'bg-gray-50 text-gray-400'
                    }`}>
                      {mem.importance}
                    </span>
                  </div>
                  
                  <div className="mb-3 flex flex-wrap gap-1.5">
                    {mem.keywords.map((kw, j) => (
                      <span key={j} className="text-[12px] text-text-sub bg-white border border-gray-200 px-2 py-0.5 rounded">
                        #{kw}
                      </span>
                    ))}
                  </div>

                  <p className="text-[13px] text-text-main leading-relaxed">
                    {mem.sourceSummary}
                  </p>
                </div>
              ))}
            </div>
          </div>

          {interactionPatterns.length > 0 && (
            <div className="bg-white border border-border-light rounded-[24px] p-8 shadow-sm md:col-span-2 gap-5 flex flex-col">
              <h2 className="text-[18px] font-semibold text-text-main">触发反应模式</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {interactionPatterns.map((pattern, i) => (
                  <div key={i} className="p-5 border border-border-light rounded-2xl bg-white shadow-sm">
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      {pattern.relationshipType && (
                        <span className="px-2 py-0.5 rounded-full bg-gray-100 text-[12px] text-text-sub">
                          {pattern.relationshipType}
                        </span>
                      )}
                      <div className="text-[14px] font-semibold text-text-main">{pattern.triggerType}</div>
                    </div>
                    <p className="text-[13px] text-text-main leading-relaxed mb-3">{pattern.responseMode}</p>
                    {pattern.evidence.length > 0 && (
                      <div className="text-[12px] text-text-sub leading-relaxed">
                        证据：{pattern.evidence.slice(0, 2).join(' / ')}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {sourceChunks.length > 0 && (
            <div className="bg-white border border-border-light rounded-[24px] p-8 shadow-sm md:col-span-2 gap-5 flex flex-col">
              <h2 className="text-[18px] font-semibold text-text-main">语料提取片段</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {sourceChunks.slice(0, 6).map((chunk) => (
                  <div key={chunk.chunk_id} className="p-4 rounded-2xl border border-border-light bg-gray-50/60">
                    <div className="flex items-center justify-between mb-2 text-[12px] text-text-sub">
                      <span>
                        {chunk.source_type === 'profile'
                          ? '资料'
                          : chunk.source_type === 'target_dialogue'
                            ? '目标台词'
                            : chunk.source_type === 'trigger_response'
                              ? '触发反应'
                              : '对话'} #{chunk.chunk_no}
                      </span>
                      <span>{statusText[chunk.status] || chunk.status}</span>
                    </div>
                    <p className="text-[13px] text-text-main leading-relaxed line-clamp-3">
                      {chunk.extraction?.summary || chunk.content}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

        </div>
      </div>
    </div>
  );
};
