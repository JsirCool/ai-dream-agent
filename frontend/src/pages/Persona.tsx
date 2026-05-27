import React, { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAppContext } from '../store/AppContext';
import { Sparkles, Save, RefreshCw, ChevronRight, UserCircle, Upload } from 'lucide-react';
import { PersonaDistillationRun, PersonaInsightsDetail, PersonaInsightsResult } from '../types';
import { api, postJson } from '../lib/api';

export const Persona: React.FC = () => {
  const navigate = useNavigate();
  const {
    persona,
    setPersona,
    personaResult,
    setPersonaResult,
    personaInsights,
    setPersonaInsights,
    personaDraftName: localName,
    setPersonaDraftName: setLocalName,
    personaDraftInfo: localInfo,
    setPersonaDraftInfo: setLocalInfo,
    personaDraftHistory: localHistory,
    setPersonaDraftHistory: setLocalHistory,
    personaCurrentRun: currentRun,
    setPersonaCurrentRun: setCurrentRun,
    personaImportedFileName: importedFileName,
    setPersonaImportedFileName: setImportedFileName,
    personaIsGenerating: isGenerating,
    setPersonaIsGenerating: setIsGenerating,
    personaSaveSuccess: saveSuccess,
    setPersonaSaveSuccess: setSaveSuccess,
    personaErrorMessage: errorMessage,
    setPersonaErrorMessage: setErrorMessage,
  } = useAppContext();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pollingRunRef = useRef('');
  const canGeneratePersona = !!localName.trim() && !!localInfo.trim() && !!localHistory.trim();

  const isRunInProgress = (run: PersonaDistillationRun | null) => (
    run?.status === 'queued' || run?.status === 'extracting' || run?.status === 'synthesizing'
  );

  const validateGenerateInput = () => {
    if (!localName.trim()) {
      setErrorMessage('请先填写博主名称，再生成人设。');
      return false;
    }
    if (!localInfo.trim()) {
      setErrorMessage('请先填写博主个人信息，再生成人设。');
      return false;
    }
    if (!localHistory.trim()) {
      setErrorMessage('请先粘贴或导入博主对话语料，再生成人设。');
      return false;
    }
    return true;
  };

  const pollDistillationRun = async (runId: string) => {
    if (pollingRunRef.current === runId) return;
    pollingRunRef.current = runId;
    try {
      while (true) {
      await new Promise((resolve) => window.setTimeout(resolve, 1500));
      const run = await api<PersonaDistillationRun>(`/api/persona/distillation-runs/${runId}`);
      setCurrentRun(run);
      if (run.status === 'review_ready') {
        if (run.persona_result) setPersonaResult(run.persona_result);
        if (run.persona_insights) setPersonaInsights(run.persona_insights);
        setIsGenerating(false);
        return;
      }
      if (run.status === 'failed') {
        setErrorMessage(run.error_message || '人设沉淀失败，请检查模型配置后重试。');
        setIsGenerating(false);
        return;
      }
      if (run.status === 'saved') {
        setIsGenerating(false);
        return;
      }
    }
    } finally {
      pollingRunRef.current = '';
    }
  };

  useEffect(() => {
    if (!currentRun?.run_id || !isRunInProgress(currentRun)) return;
    setIsGenerating(true);
    pollDistillationRun(currentRun.run_id).catch((error) => {
      setErrorMessage(error instanceof Error ? error.message : '\u4eba\u8bbe\u8fdb\u5ea6\u5237\u65b0\u5931\u8d25\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5\u3002');
      setIsGenerating(false);
    });
  }, [currentRun?.run_id]);

  const handleGenerate = async () => {
    if (isGenerating) return;
    if (!validateGenerateInput()) return;
    
    setIsGenerating(true);
    setSaveSuccess(false);
    setErrorMessage('');
    setCurrentRun(null);
    setPersona({
      name: localName.trim(),
      personalInfo: localInfo.trim(),
      dialogueHistory: localHistory.trim(),
    });
    
    try {
      const run = await postJson<PersonaDistillationRun>('/api/persona/generate', {
        blogger_name: localName.trim(),
        profile: localInfo.trim(),
        dialogue_samples: localHistory.trim(),
      });
      setCurrentRun(run);
      if (run.persona_result) setPersonaResult(run.persona_result);
      if (run.persona_insights) setPersonaInsights(run.persona_insights);
      if (run.status === 'review_ready') {
        setIsGenerating(false);
      } else {
        await pollDistillationRun(run.run_id);
      }
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : '人设生成失败，请稍后再试。');
      setIsGenerating(false);
    }
  };

  const handleClear = () => {
    setLocalName('');
    setLocalInfo('');
    setLocalHistory('');
    setImportedFileName('');
    setPersona({ name: '', personalInfo: '', dialogueHistory: '' });
    setPersonaResult(null);
    setPersonaInsights(null);
    setCurrentRun(null);
    setSaveSuccess(false);
    setErrorMessage('');
    setIsGenerating(false);
  };

  const handleImportMarkdown = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.md')) {
      setErrorMessage('目前只支持导入 .md 格式的人设对话语料文件。');
      event.target.value = '';
      return;
    }
    try {
      const content = await file.text();
      const cleaned = content.trim();
      if (!cleaned) {
        setErrorMessage('这个 Markdown 文件没有可导入的文本内容。');
        event.target.value = '';
        return;
      }
      setLocalHistory((current) => (
        current.trim()
          ? `${current.trim()}\n\n---\n\n${cleaned}`
          : cleaned
      ));
      setImportedFileName(file.name);
      setErrorMessage('');
    } catch {
      setErrorMessage('读取 Markdown 文件失败，请确认文件没有被占用后重试。');
    } finally {
      event.target.value = '';
    }
  };

  const handleSave = async () => {
    if (!personaResult) return;
    setErrorMessage('');
    setPersona({
      name: localName,
      personalInfo: localInfo,
      dialogueHistory: localHistory
    });
    try {
      if (currentRun?.run_id && currentRun.status === 'review_ready') {
        const confirmed = await postJson<PersonaDistillationRun>(
          `/api/persona/distillation-runs/${currentRun.run_id}/confirm`,
          {}
        );
        setCurrentRun(confirmed);
        if (confirmed.persona_result) setPersonaResult(confirmed.persona_result);
        if (confirmed.persona_insights) setPersonaInsights(confirmed.persona_insights);
        setSaveSuccess(true);
        setTimeout(() => setSaveSuccess(false), 3000);
        return;
      }
      const saved = await postJson<{ insights?: PersonaInsightsDetail; persona_insights?: PersonaInsightsDetail }>(
        '/api/persona/save',
        {
          blogger_name: localName,
          profile: localInfo,
          dialogue_samples: localHistory,
          persona_result: personaResult,
          persona_insights: personaInsights,
        }
      );
      const insights = saved.insights || saved.persona_insights;
      if (insights) setPersonaInsights(insights);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : '保存失败，请稍后再试。');
    }
  };

  const runMessage = currentRun?.stage_detail?.message || (
    currentRun?.status === 'queued' ? '任务已创建，等待开始。' :
    currentRun?.status === 'extracting' ? '正在提取语料特征。' :
    currentRun?.status === 'synthesizing' ? '正在综合人设预览。' :
    currentRun?.status === 'review_ready' ? '人设预览已生成，确认后写入记忆库。' :
    currentRun?.status === 'saved' ? '已确认保存到后端记忆库。' :
    currentRun?.status === 'failed' ? '人设沉淀失败。' : ''
  );

  return (
    <div className="flex-1 overflow-y-auto lg:overflow-hidden p-6 lg:p-8 relative flex flex-col items-center bg-[#FAFAFC] z-10">
      <div className="max-w-[1120px] w-full h-full min-h-0 flex flex-col gap-5">
        
        {/* Header */}
        <div className="flex items-end justify-between border-b border-black/[0.04] pb-4">
          <div>
            <h1 className="text-[24px] font-bold tracking-tight text-black">创建博主人设</h1>
            <p className="text-[13px] text-gray-500 mt-1.5 max-w-lg leading-relaxed font-medium">
              输入博主资料和真实对话语料，让 AI 提取这个人的表达方式和记忆基础。
            </p>
          </div>
          <button
            onClick={() => navigate('/persona/insights')}
            className="flex items-center gap-1.5 text-[13px] text-gray-600 hover:text-black font-semibold transition-colors bg-white px-3.5 py-2 rounded-xl border border-black/[0.04] shadow-[0_2px_10px_rgb(0,0,0,0.02)]"
          >
            查看沉淀结果
            <ChevronRight size={15} />
          </button>
        </div>
        {errorMessage && (
          <div className="p-3 rounded-[14px] text-[13px] font-medium bg-red-50 text-red-700 border border-red-100 shadow-sm">
            {errorMessage}
          </div>
        )}
        {currentRun && currentRun.status !== 'failed' && (
          <div className="p-3 rounded-[14px] bg-white border border-black/[0.04] shadow-[0_2px_10px_rgb(0,0,0,0.02)]">
            <div className="flex items-center justify-between gap-4 text-[12px] font-medium text-gray-500 mb-2">
              <span>{runMessage}</span>
              <span>{currentRun.progress}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-gray-100 overflow-hidden">
              <div
                className="h-full rounded-full bg-black transition-all duration-500"
                style={{ width: `${Math.max(4, currentRun.progress)}%` }}
              />
            </div>
          </div>
        )}

        <div className="flex flex-col lg:flex-row gap-7 min-h-0 lg:flex-1">
          
          {/* Form Area */}
          <div className="flex-1 space-y-5">
            <div className="space-y-2">
              <label className="text-[13px] font-semibold text-black ml-1">博主名称</label>
              <input
                type="text"
                placeholder="如：贱笑"
                value={localName}
                onChange={(e) => setLocalName(e.target.value)}
                className="w-full px-4 py-3 rounded-[15px] bg-white border border-black/[0.06] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:border-black transition-all text-[13px] shadow-[0_2px_10px_rgb(0,0,0,0.02)] placeholder:text-gray-400"
              />
            </div>

            <div className="space-y-2">
              <label className="text-[13px] font-semibold text-black ml-1">博主个人信息</label>
              <textarea
                placeholder="出生地、家庭背景、语言、性格特点、内容领域、成长经历等。"
                value={localInfo}
                onChange={(e) => setLocalInfo(e.target.value)}
                rows={3}
                className="w-full px-4 py-3 rounded-[15px] bg-white border border-black/[0.06] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:border-black transition-all text-[13px] shadow-[0_2px_10px_rgb(0,0,0,0.02)] resize-none placeholder:text-gray-400"
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-3">
                <label className="text-[13px] font-semibold text-black ml-1">博主对话语料</label>
                <div className="flex items-center gap-2">
                  {importedFileName && (
                    <span className="max-w-[180px] truncate text-[11px] font-medium text-gray-400">
                      已导入：{importedFileName}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="h-8 inline-flex items-center gap-1.5 rounded-full border border-black/[0.06] bg-white px-3 text-[12px] font-semibold text-gray-600 shadow-[0_2px_10px_rgb(0,0,0,0.02)] transition hover:bg-gray-50 hover:text-black"
                  >
                    <Upload size={13} />
                    导入 .md
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".md,text/markdown,text/plain"
                    onChange={handleImportMarkdown}
                    className="hidden"
                    aria-label="导入 Markdown 对话语料"
                  />
                </div>
              </div>
              <textarea
                placeholder="把博主和他人的对话内容粘贴到这里，AI 会从中提取语言风格、常用表达和记忆线索。"
                value={localHistory}
                onChange={(e) => setLocalHistory(e.target.value)}
                rows={5}
                className="w-full px-4 py-3 rounded-[15px] bg-white border border-black/[0.06] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:border-black transition-all text-[13px] shadow-[0_2px_10px_rgb(0,0,0,0.02)] resize-none placeholder:text-gray-400"
              />
            </div>

            <div className="pt-1 flex items-center gap-3">
              <button
                onClick={handleGenerate}
                disabled={isGenerating || !canGeneratePersona}
                className="flex items-center justify-center gap-2 px-6 py-3 rounded-[14px] bg-black text-white text-[13px] font-semibold hover:bg-gray-800 transition-all shadow-[0_8px_30px_rgb(0,0,0,0.08)] hover:shadow-[0_8px_30px_rgb(0,0,0,0.12)] disabled:opacity-50 disabled:cursor-not-allowed hover:-translate-y-0.5"
              >
                {isGenerating ? <RefreshCw size={16} className="animate-spin" /> : <Sparkles size={16} />}
                {isGenerating ? '正在分析提取...' : 'AI 生成人设'}
              </button>
              
              <button
                onClick={handleClear}
                className="px-5 py-3 rounded-[14px] text-gray-500 text-[13px] font-medium hover:bg-black/[0.04] transition-colors"
              >
                清空内容
              </button>
            </div>
          </div>

          {/* Preview Area */}
          <div className="w-full lg:w-[390px] shrink-0 lg:self-stretch min-h-0">
            {personaResult ? (
              <div className="bg-white border border-black/[0.06] rounded-[22px] p-5 shadow-[0_8px_30px_rgb(0,0,0,0.04)] flex flex-col h-full min-h-[420px] lg:min-h-0">
                <h3 className="text-[15px] font-bold text-black mb-4 flex items-center gap-2">
                  <Sparkles size={17} className="text-black" />
                  <span className="bg-gradient-to-r from-gray-900 to-gray-600 bg-clip-text text-transparent">AI 生成人设预览</span>
                </h3>
                
                <div className="space-y-3 flex-1 min-h-0 overflow-y-auto overscroll-contain pr-2 custom-scrollbar">
                  <div className="space-y-1">
                    <div className="text-[11px] font-bold text-gray-400">身份摘要</div>
                    <p className="text-[12px] text-gray-800 leading-relaxed font-medium">{personaResult.identity}</p>
                  </div>
                  
                  <div className="space-y-2">
                    <div className="text-[11px] font-bold text-gray-400">性格与表达特征</div>
                    <div className="flex flex-wrap gap-1.5">
                      {personaResult.character.map((tag, i) => (
                        <span key={i} className="px-2.5 py-1 bg-[#F5F5F7] text-gray-700 rounded-lg text-[11px] font-semibold border border-black/[0.04]">
                          {tag}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div className="space-y-1 outline-none">
                    <div className="text-[11px] font-bold text-gray-400">常用语言风格</div>
                    <ul className="text-[12px] text-gray-700 space-y-1 ml-4 list-disc marker:text-gray-300 font-medium">
                      {personaResult.style.map((item, i) => (
                        <li key={i} className="pl-1 leading-snug">{item}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="space-y-1">
                    <div className="text-[11px] font-bold text-gray-400">内容偏好</div>
                    <ul className="text-[12px] text-gray-700 space-y-1 ml-4 justify-start list-disc marker:text-gray-300 font-medium">
                      {personaResult.preferences.map((item, i) => (
                        <li key={i} className="pl-1 leading-snug">{item}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="space-y-1">
                    <div className="text-[11px] font-bold text-gray-400">记忆候选项</div>
                    <ul className="text-[12px] text-gray-700 space-y-1 ml-4 list-disc marker:text-gray-300 font-medium">
                      {personaResult.memoryCandidates.map((item, i) => (
                        <li key={i} className="pl-1 leading-snug">{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                <div className="mt-4 pt-4 border-t border-black/[0.06] flex gap-2">
                  <button
                    onClick={handleSave}
                    disabled={isGenerating || (currentRun?.status ? currentRun.status !== 'review_ready' : false)}
                    className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-[13px] bg-[#FAFAFC] text-black text-[12px] font-semibold border border-black/[0.08] hover:bg-black/[0.02] hover:border-black/[0.15] transition-all shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Save size={14} />
                    确认保存
                  </button>
                  <button
                    onClick={handleGenerate}
                    disabled={isGenerating}
                    className="flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-[13px] text-gray-500 border border-transparent text-[12px] font-semibold hover:bg-black/[0.04] transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {isGenerating && <RefreshCw size={13} className="animate-spin" />}
                    {isGenerating ? '重新生成中...' : '重新生成'}
                  </button>
                </div>
                
                {saveSuccess && (
                  <div className="mt-3 p-3 bg-[#F6FDF9] text-[#22C55E] text-[12px] font-medium rounded-xl text-center border border-[#22C55E]/20 shadow-sm flex items-center justify-center gap-2">
                     已保存人设并生成记忆基础
                  </div>
                )}
              </div>
            ) : (
              <div className="h-full min-h-[320px] border-2 border-dashed border-black/[0.08] rounded-[22px] flex flex-col items-center justify-center text-center px-6 bg-white/50 text-gray-400">
                <div className="w-14 h-14 rounded-[18px] bg-white flex items-center justify-center mb-4 border border-black/[0.04] shadow-sm">
                  <UserCircle size={28} strokeWidth={1.5} className="text-gray-300" />
                </div>
                <p className="text-[12px] font-medium max-w-[190px] leading-relaxed">填写左侧信息并点击生成<br/>预览将显示在这里</p>
              </div>
            )}
          </div>
        </div>
      </div>
      
      <style>{`
        .custom-scrollbar {
          scrollbar-width: thin;
          scrollbar-color: #D1D5DB transparent;
        }
        .custom-scrollbar::-webkit-scrollbar {
          width: 4px;
        }
        .custom-scrollbar::-webkit-scrollbar-track {
          background: transparent;
        }
        .custom-scrollbar::-webkit-scrollbar-thumb {
          background-color: #D1D5DB;
          border-radius: 20px;
        }
        .custom-scrollbar::-webkit-scrollbar-thumb:hover {
          background-color: #9CA3AF;
        }
      `}</style>
    </div>
  );
};
