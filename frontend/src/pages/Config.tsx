import React, { useEffect, useMemo, useState } from 'react';
import { useAppContext } from '../store/AppContext';
import { KeyRound, Cpu, CheckCircle2 } from 'lucide-react';
import { ModelProvider } from '../types';
import { postJson } from '../lib/api';

const PROVIDER_LABELS: Record<string, string> = {
  openai: 'OpenAI',
  deepseek: 'DeepSeek',
  doubao: '豆包',
  custom: '自定义',
};

type Status = 'idle' | 'saving' | 'testing' | 'success' | 'error';

export const Config: React.FC = () => {
  const { modelSettings, refreshModelSettings } = useAppContext();
  const providers = modelSettings.providers;
  const [selectedProviderId, setSelectedProviderId] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [modelName, setModelName] = useState('');
  const [wireApi, setWireApi] = useState('chat_completions');
  const [reasoningEffort, setReasoningEffort] = useState('medium');
  const [disableResponseStorage, setDisableResponseStorage] = useState(false);
  const [testStatus, setTestStatus] = useState<Status>('idle');
  const [statusText, setStatusText] = useState('');

  const selectedProvider = useMemo(
    () => providers.find((item) => item.provider_id === selectedProviderId) || providers[0],
    [providers, selectedProviderId],
  );

  useEffect(() => {
    if (!providers.length) return;
    const next = modelSettings.active_provider || providers[0];
    if (!selectedProviderId || !providers.some((item) => item.provider_id === selectedProviderId)) {
      setSelectedProviderId(next.provider_id);
    }
  }, [modelSettings.active_provider, providers, selectedProviderId]);

  useEffect(() => {
    if (!selectedProvider) return;
    setDisplayName(selectedProvider.display_name);
    setBaseUrl(selectedProvider.base_url);
    setModelName(selectedProvider.model || '');
    setWireApi(selectedProvider.wire_api || 'chat_completions');
    setReasoningEffort(selectedProvider.reasoning_effort || 'medium');
    setDisableResponseStorage(!!selectedProvider.disable_response_storage);
    setApiKey('');
    setTestStatus('idle');
    setStatusText('');
  }, [selectedProvider]);

  const saveProvider = async (): Promise<ModelProvider> => {
    if (!selectedProvider) throw new Error('请选择一个模型供应商');
    const saved = await postJson<ModelProvider>('/api/settings/models', {
      provider_id: selectedProvider.provider_id,
      provider_type: selectedProvider.provider_type,
      display_name: displayName.trim() || PROVIDER_LABELS[selectedProvider.provider_type] || '自定义',
      base_url: baseUrl.trim(),
      api_key: apiKey.trim(),
      model: modelName.trim(),
      wire_api: wireApi,
      reasoning_effort: reasoningEffort,
      disable_response_storage: disableResponseStorage,
    });
    await refreshModelSettings();
    setSelectedProviderId(saved.provider_id);
    return saved;
  };

  const handleSave = async () => {
    setTestStatus('saving');
    try {
      await saveProvider();
      setTestStatus('success');
      setStatusText('配置已保存');
    } catch (error) {
      setTestStatus('error');
      setStatusText(error instanceof Error ? error.message : '保存失败');
    }
  };

  const handleTest = async () => {
    setTestStatus('testing');
    try {
      const saved = await saveProvider();
      const result = await postJson<{ message: string }>('/api/settings/models/test', {
        provider_id: saved.provider_id,
      });
      setTestStatus('success');
      setStatusText(result.message || '连接成功，可以开始使用');
    } catch (error) {
      setTestStatus('error');
      setStatusText(error instanceof Error ? error.message : '连接失败，请检查 Key 或网络状态');
    }
  };

  const handleActivate = async () => {
    setTestStatus('saving');
    try {
      const saved = await saveProvider();
      await postJson<ModelProvider>('/api/settings/models/activate', { provider_id: saved.provider_id });
      await refreshModelSettings();
      setTestStatus('success');
      setStatusText('已设为当前启用模型');
    } catch (error) {
      setTestStatus('error');
      setStatusText(error instanceof Error ? error.message : '启用失败，请检查配置');
    }
  };

  const handleClear = async () => {
    if (!selectedProvider) return;
    setTestStatus('saving');
    try {
      await postJson<ModelProvider>('/api/settings/models/clear', {
        provider_id: selectedProvider.provider_id,
      });
      setApiKey('');
      await refreshModelSettings();
      setTestStatus('idle');
      setStatusText('配置已清除');
    } catch (error) {
      setTestStatus('error');
      setStatusText(error instanceof Error ? error.message : '清除失败');
    }
  };

  const activeProvider = modelSettings.active_provider;
  const selectedMaskedKey = selectedProvider?.masked_key || '';
  const statusMessage =
    statusText ||
    (activeProvider
      ? `当前启用：${activeProvider.display_name}${activeProvider.model ? ` · ${activeProvider.model}` : ''}`
      : '还没有启用大模型配置');

  return (
    <div className="flex-1 overflow-hidden p-6 lg:p-8 bg-[#FAFAFC] relative z-10">
      <div className="max-w-2xl mx-auto w-full h-full min-h-0 flex flex-col gap-5">
        
        {/* Header */}
        <div>
          <h1 className="text-[24px] font-bold tracking-tight text-black">模型配置</h1>
          <p className="text-[13px] font-medium text-gray-500 mt-1.5">
            配置并启用一个大模型供应商，让 AI 做梦智能体可以调用真实模型能力。
          </p>
        </div>

        {/* Status Alert */}
        <div className={`px-4 py-3 rounded-[14px] text-[13px] font-medium flex items-center gap-3 transition-colors shadow-sm ${
          testStatus === 'success' ? 'bg-[#F6FDF9] text-[#22C55E] border border-[#22C55E]/20' :
          testStatus === 'error' ? 'bg-red-50 text-red-700 border border-red-100' :
          activeProvider ? 'bg-white text-black border border-black/[0.06]' :
          'bg-gray-50 text-gray-500 border border-black/[0.04]'
        }`}>
          {testStatus === 'success' && <CheckCircle2 size={18} />}
          {statusMessage}
        </div>

        {/* Form Card */}
        <div className="bg-white rounded-[22px] border border-black/[0.06] shadow-[0_8px_30px_rgb(0,0,0,0.04)] flex-1 min-h-0 overflow-hidden flex flex-col">
          <div className="shrink-0 p-6 pb-4 border-b border-black/[0.04]">
            <div className="space-y-2">
              <label className="text-[13px] font-semibold text-black">模型供应商</label>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                {providers.map((provider) => (
                  <button
                    key={provider.provider_id}
                    onClick={() => setSelectedProviderId(provider.provider_id)}
                    className={`px-4 py-2.5 rounded-[14px] text-[13px] font-semibold border transition-all ${
                      selectedProviderId === provider.provider_id
                        ? 'bg-black text-white border-black shadow-sm'
                        : 'bg-[#FAFAFC] text-gray-600 border-black/[0.04] hover:bg-black/[0.04]'
                    }`}
                  >
                    {provider.display_name || PROVIDER_LABELS[provider.provider_type] || '自定义'}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain p-6 space-y-5 custom-scrollbar">
            {selectedProvider?.provider_type === 'custom' && (
              <div className="space-y-2">
                <label className="text-[13px] font-semibold text-black">供应商名称</label>
                <input
                  type="text"
                  placeholder="自定义兼容模型"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px] placeholder:text-gray-400"
                />
              </div>
            )}

          <div className="space-y-2">
            <label className="text-[13px] font-semibold text-black flex items-center gap-2">
              <KeyRound size={16} className="text-black" />
              API 密钥
            </label>
            <input
              type="password"
              placeholder="请输入当前供应商的 API 密钥"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px] placeholder:text-gray-400"
            />
            {selectedMaskedKey && !apiKey && (
              <p className="text-[12px] text-text-sub mt-1.5 ml-1">已配置，尾号 {selectedMaskedKey}</p>
            )}
          </div>

          <div className="space-y-2">
            <label className="text-[13px] font-semibold text-black">接口地址</label>
            <input
              type="text"
              placeholder="https://api.openai.com/v1/chat/completions"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px] placeholder:text-gray-400"
            />
          </div>

          <div className="space-y-2">
            <label className="text-[13px] font-semibold text-black flex items-center gap-2">
              <Cpu size={16} className="text-black" />
              模型名称
            </label>
            <input
              type="text"
              placeholder="请输入模型名称"
              value={modelName}
              onChange={(e) => setModelName(e.target.value)}
              className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px] placeholder:text-gray-400"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-2">
              <label className="text-[13px] font-semibold text-black">API 类型</label>
              <select
                value={wireApi}
                onChange={(e) => setWireApi(e.target.value)}
                className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px]"
              >
                <option value="chat_completions">Chat Completions</option>
                <option value="responses">Responses</option>
              </select>
            </div>
            <div className="space-y-2">
              <label className="text-[13px] font-semibold text-black">推理强度</label>
              <select
                value={reasoningEffort}
                onChange={(e) => setReasoningEffort(e.target.value)}
                className="w-full px-4 py-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] focus:outline-none focus:ring-2 focus:ring-black/[0.05] focus:bg-white focus:border-black transition-all text-[13px]"
              >
                <option value="none">none</option>
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="xhigh">xhigh</option>
              </select>
            </div>
          </div>

          <label className="flex items-center justify-between gap-3 rounded-[15px] bg-[#FAFAFC] border border-black/[0.04] px-4 py-3">
            <span className="text-[13px] font-semibold text-black">不保存模型响应记录</span>
            <input
              type="checkbox"
              checked={disableResponseStorage}
              onChange={(e) => setDisableResponseStorage(e.target.checked)}
              className="h-4 w-4 accent-black"
            />
          </label>
          
          <div className="pt-2 flex flex-wrap gap-3">
            <button
              onClick={handleSave}
              disabled={testStatus === 'saving' || testStatus === 'testing'}
              className="px-5 py-2.5 rounded-[13px] bg-black text-white text-[13px] font-semibold hover:bg-gray-800 transition-colors shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {testStatus === 'saving' ? '保存中...' : '保存配置'}
            </button>
            <button
              onClick={handleTest}
              disabled={testStatus === 'testing' || testStatus === 'saving'}
              className="px-5 py-2.5 rounded-[13px] bg-[#F5F5F7] text-black border border-transparent text-[13px] font-semibold hover:bg-black/[0.05] transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {testStatus === 'testing' ? '测试中...' : '测试连接'}
            </button>
            <button
              onClick={handleActivate}
              disabled={testStatus === 'testing' || testStatus === 'saving'}
              className="px-5 py-2.5 rounded-[13px] bg-[#F5F5F7] text-black border border-transparent text-[13px] font-semibold hover:bg-black/[0.05] transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              设为当前模型
            </button>
            <div className="flex-1" />
            <button
              onClick={handleClear}
              className="px-4 py-2.5 rounded-[13px] text-gray-500 text-[13px] font-semibold hover:bg-red-50 hover:text-red-600 transition-colors"
            >
              清除配置
            </button>
          </div>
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
