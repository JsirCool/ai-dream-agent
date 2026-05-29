import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Cpu, KeyRound, Power, Trash2, Wifi } from 'lucide-react';
import { postJson } from '../../lib/api';
import { useAppContext } from '../../store/AppContext';
import { ModelProvider } from '../../types';

const PROVIDER_LABELS: Record<string, string> = {
  openai: 'OpenAI',
  deepseek: 'DeepSeek',
  doubao: '豆包',
  custom: '自定义',
};

type Status = 'idle' | 'saving' | 'testing' | 'success' | 'error';

export const ModelConfigPanel: React.FC = () => {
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
  const [status, setStatus] = useState<Status>('idle');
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
    setStatus('idle');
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
    setStatus('saving');
    try {
      await saveProvider();
      setStatus('success');
      setStatusText('配置已保存');
    } catch (error) {
      setStatus('error');
      setStatusText(error instanceof Error ? error.message : '保存失败');
    }
  };

  const handleTest = async () => {
    setStatus('testing');
    try {
      const saved = await saveProvider();
      const result = await postJson<{ message: string }>('/api/settings/models/test', {
        provider_id: saved.provider_id,
      });
      setStatus('success');
      setStatusText(result.message || '连接成功');
    } catch (error) {
      setStatus('error');
      setStatusText(error instanceof Error ? error.message : '连接失败');
    }
  };

  const handleActivate = async () => {
    setStatus('saving');
    try {
      const saved = await saveProvider();
      await postJson<ModelProvider>('/api/settings/models/activate', { provider_id: saved.provider_id });
      await refreshModelSettings();
      setStatus('success');
      setStatusText('已设为当前模型');
    } catch (error) {
      setStatus('error');
      setStatusText(error instanceof Error ? error.message : '启用失败');
    }
  };

  const handleClear = async () => {
    if (!selectedProvider) return;
    setStatus('saving');
    try {
      await postJson<ModelProvider>('/api/settings/models/clear', { provider_id: selectedProvider.provider_id });
      setApiKey('');
      await refreshModelSettings();
      setStatus('idle');
      setStatusText('配置已清除');
    } catch (error) {
      setStatus('error');
      setStatusText(error instanceof Error ? error.message : '清除失败');
    }
  };

  const activeProvider = modelSettings.active_provider;
  const selectedMaskedKey = selectedProvider?.masked_key || '';
  const statusMessage =
    statusText ||
    (activeProvider
      ? `当前启用：${activeProvider.display_name}${activeProvider.model ? ` / ${activeProvider.model}` : ''}`
      : '还没有启用大模型配置');

  return (
    <div className="h-full min-h-0 max-w-3xl mx-auto flex flex-col gap-4">
      <div>
        <h1 className="text-[24px] font-bold tracking-tight text-black">模型配置</h1>
        <p className="mt-1 text-[13px] font-medium text-gray-500">配置聊天、做梦和评测使用的模型运行时。</p>
      </div>

      <div
        className={`rounded-[8px] border px-4 py-3 text-[13px] font-medium flex items-center gap-2 ${
          status === 'success'
            ? 'border-green-200 bg-green-50 text-green-700'
            : status === 'error'
              ? 'border-red-100 bg-red-50 text-red-700'
              : 'border-black/[0.06] bg-white text-gray-600'
        }`}
      >
        {status === 'success' && <CheckCircle2 size={16} />}
        {statusMessage}
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto rounded-[8px] border border-black/[0.06] bg-white p-5">
        <div className="space-y-5">
          <div className="space-y-2">
            <label className="text-[13px] font-semibold text-black">模型供应商</label>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {providers.map((provider) => (
                <button
                  key={provider.provider_id}
                  onClick={() => setSelectedProviderId(provider.provider_id)}
                  className={`h-10 rounded-[8px] border px-3 text-[13px] font-semibold transition ${
                    selectedProviderId === provider.provider_id
                      ? 'border-black bg-black text-white'
                      : 'border-black/[0.06] bg-[#FAFAFC] text-gray-600 hover:bg-black/[0.04]'
                  }`}
                >
                  {provider.display_name || PROVIDER_LABELS[provider.provider_type] || '自定义'}
                </button>
              ))}
            </div>
          </div>

          {selectedProvider?.provider_type === 'custom' && (
            <label className="block space-y-2">
              <span className="text-[13px] font-semibold text-black">供应商名称</span>
              <input
                type="text"
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
              />
            </label>
          )}

          <label className="block space-y-2">
            <span className="flex items-center gap-2 text-[13px] font-semibold text-black">
              <KeyRound size={16} /> API 密钥
            </span>
            <input
              type="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder={selectedMaskedKey ? `已配置，尾号 ${selectedMaskedKey}` : '输入当前供应商的 API Key'}
              className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
            />
          </label>

          <label className="block space-y-2">
            <span className="text-[13px] font-semibold text-black">接口地址</span>
            <input
              type="text"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
              className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
            />
          </label>

          <label className="block space-y-2">
            <span className="flex items-center gap-2 text-[13px] font-semibold text-black">
              <Cpu size={16} /> 模型名称
            </span>
            <input
              type="text"
              value={modelName}
              onChange={(event) => setModelName(event.target.value)}
              className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
            />
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block space-y-2">
              <span className="text-[13px] font-semibold text-black">API 类型</span>
              <select
                value={wireApi}
                onChange={(event) => setWireApi(event.target.value)}
                className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
              >
                <option value="chat_completions">Chat Completions</option>
                <option value="responses">Responses</option>
              </select>
            </label>
            <label className="block space-y-2">
              <span className="text-[13px] font-semibold text-black">推理强度</span>
              <select
                value={reasoningEffort}
                onChange={(event) => setReasoningEffort(event.target.value)}
                className="w-full rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3 text-[13px] outline-none focus:border-black"
              >
                <option value="none">none</option>
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="xhigh">xhigh</option>
              </select>
            </label>
          </div>

          <label className="flex items-center justify-between gap-3 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 py-3">
            <span className="text-[13px] font-semibold text-black">不保存模型响应记录</span>
            <input
              type="checkbox"
              checked={disableResponseStorage}
              onChange={(event) => setDisableResponseStorage(event.target.checked)}
              className="h-4 w-4 accent-black"
            />
          </label>

          <div className="flex flex-wrap gap-2 pt-1">
            <button
              onClick={handleSave}
              disabled={status === 'saving' || status === 'testing'}
              className="inline-flex h-10 items-center gap-2 rounded-[8px] bg-black px-4 text-[13px] font-semibold text-white disabled:opacity-50"
            >
              <CheckCircle2 size={16} /> 保存
            </button>
            <button
              onClick={handleTest}
              disabled={status === 'saving' || status === 'testing'}
              className="inline-flex h-10 items-center gap-2 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 text-[13px] font-semibold text-gray-700 disabled:opacity-50"
            >
              <Wifi size={16} /> 测试
            </button>
            <button
              onClick={handleActivate}
              disabled={status === 'saving' || status === 'testing'}
              className="inline-flex h-10 items-center gap-2 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-4 text-[13px] font-semibold text-gray-700 disabled:opacity-50"
            >
              <Power size={16} /> 启用
            </button>
            <button
              onClick={handleClear}
              className="inline-flex h-10 items-center gap-2 rounded-[8px] px-4 text-[13px] font-semibold text-gray-500 hover:bg-red-50 hover:text-red-600"
            >
              <Trash2 size={16} /> 清除
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
