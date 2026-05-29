import React, { useState, useRef, useEffect } from 'react';
import { useAppContext } from '../store/AppContext';
import { Check, ChevronDown, Send } from 'lucide-react';
import { AgentChatResponse, ChatMessage, CurrentPersona } from '../types';
import { api, postJson } from '../lib/api';
import { formatLifeSelectionLabel, nodeConversationKey } from './config/lifeNodeActions';

const identityOptions = [
  '我自己',
  '老婆',
  '兄弟',
  '朋友',
  '粉丝',
  '路人',
  '妈妈',
  '爸爸',
  '品牌方',
  '自定义',
];

const loadChatIdentity = () => {
  try {
    const saved = localStorage.getItem('app_chat_identity');
    if (!saved) return { selected: '我自己', custom: '' };
    const parsed = JSON.parse(saved);
    return {
      selected: typeof parsed.selected === 'string' ? parsed.selected : '我自己',
      custom: typeof parsed.custom === 'string' ? parsed.custom : '',
    };
  } catch {
    return { selected: '我自己', custom: '' };
  }
};

export const Chat: React.FC = () => {
  const {
    config,
    persona,
    setPersona,
    messages,
    addMessage,
    clearMessages,
    currentConversationId,
    setCurrentConversationId,
    contextSyncEnabled,
    setContextSyncEnabled,
    refreshConversations,
    loadConversation,
    lifeSelection
  } = useAppContext();
  const [input, setInput] = useState('');
  const [isGenerating, setIsGenerating] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [identityState, setIdentityState] = useState(loadChatIdentity);
  const [isIdentityOpen, setIsIdentityOpen] = useState(false);
  const endOfMessagesRef = useRef<HTMLDivElement>(null);
  const identityRef = useRef<HTMLDivElement>(null);
  const lastNodeConversationKeyRef = useRef('');

  const chatName = persona.name.trim() || 'AI Dream';
  const assistantAvatarSrc = '/ai-dream-avatar.jpg';
  const speakerIdentity = identityState.selected === '自定义'
    ? identityState.custom.trim() || '自定义身份'
    : identityState.selected;
  const shouldShowProviderWarning = config.healthLoaded && !config.configured;
  const canSendMessage = config.configured && !isGenerating && !!input.trim();
  const lifeContextLabel = formatLifeSelectionLabel(lifeSelection);
  const activeNodeConversationKey = nodeConversationKey(lifeSelection);

  const saveIdentityState = (next: { selected: string; custom: string }) => {
    setIdentityState(next);
    localStorage.setItem('app_chat_identity', JSON.stringify(next));
  };

  const scrollToBottom = () => {
    endOfMessagesRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isGenerating]);

  useEffect(() => {
    if (!activeNodeConversationKey || lastNodeConversationKeyRef.current === activeNodeConversationKey) return;
    lastNodeConversationKeyRef.current = activeNodeConversationKey;
    const savedConversationId = localStorage.getItem(activeNodeConversationKey);
    if (!savedConversationId) {
      clearMessages();
      return;
    }
    loadConversation(savedConversationId).catch(() => {
      localStorage.removeItem(activeNodeConversationKey);
      clearMessages();
    });
  }, [activeNodeConversationKey]);

  useEffect(() => {
    let cancelled = false;
    api<CurrentPersona>('/api/persona/current')
      .then((current) => {
        if (cancelled || !current.configured || !current.name.trim()) return;
        setPersona({
          ...persona,
          name: current.name.trim(),
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const handlePointerDown = (event: MouseEvent) => {
      if (!identityRef.current?.contains(event.target as Node)) {
        setIsIdentityOpen(false);
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    return () => document.removeEventListener('mousedown', handlePointerDown);
  }, []);

  // ... (handleSend and handleKeyDown mostly same)

  const handleSend = async () => {
    if (!input.trim() || isGenerating || !config.configured) return;

    const userMsg: ChatMessage = {
      id: Date.now().toString(),
      role: 'user',
      content: input.trim(),
      createdAt: Date.now()
    };

    addMessage(userMsg);
    setInput('');
    setIsGenerating(true);
    setErrorMessage('');

    try {
      const result = await postJson<AgentChatResponse>('/api/agent/chat', {
        message: userMsg.content,
        conversation_id: currentConversationId || undefined,
        sync_context: contextSyncEnabled,
        speaker_identity: speakerIdentity,
        tree_id: lifeSelection.treeId || undefined,
        branch_id: lifeSelection.branchId || undefined,
        node_id: lifeSelection.nodeId || undefined,
      });
      const assistantMsg: ChatMessage = {
        id: (Date.now() + 1).toString(),
        role: 'assistant',
        content: result.reply || result.response || '模型没有返回内容。',
        createdAt: Date.now()
      };
      addMessage(assistantMsg);
      if (result.conversation_id) {
        setCurrentConversationId(result.conversation_id);
        if (activeNodeConversationKey) {
          localStorage.setItem(activeNodeConversationKey, result.conversation_id);
        }
      }
      refreshConversations().catch(() => {});
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : '发送失败，请稍后再试。');
    } finally {
      setIsGenerating(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col h-full bg-white relative z-10 w-full overflow-hidden">
      {/* Header - macOS sleek Title Bar */}
      <div className="h-14 flex items-center justify-center px-10 border-b border-gray-100 bg-white/80 backdrop-blur-xl shrink-0 relative z-20">
        <div ref={identityRef} className="absolute left-6 top-1/2 -translate-y-1/2 flex items-center gap-2">
          <span className="text-[11px] font-medium text-gray-400 hidden sm:inline">我的身份</span>
          <div className="relative">
            <button
              type="button"
              onClick={() => setIsIdentityOpen((open) => !open)}
              className="h-8 min-w-[86px] rounded-full border border-gray-200 bg-white px-3 text-[12px] font-medium text-gray-700 outline-none transition hover:bg-gray-50 focus:border-blue-300 focus:ring-2 focus:ring-blue-100 flex items-center justify-between gap-2 shadow-sm"
              aria-haspopup="listbox"
              aria-expanded={isIdentityOpen}
              aria-label="我的身份"
            >
              <span>{identityState.selected}</span>
              <ChevronDown size={14} className={`text-gray-400 transition-transform ${isIdentityOpen ? 'rotate-180' : ''}`} />
            </button>
            {isIdentityOpen && (
              <div
                role="listbox"
                className="absolute left-0 top-10 w-[132px] rounded-2xl border border-black/[0.06] bg-white/95 p-1.5 shadow-[0_18px_40px_rgba(15,23,42,0.12)] backdrop-blur-xl z-50"
              >
                {identityOptions.map((option) => {
                  const active = option === identityState.selected;
                  return (
                    <button
                      key={option}
                      type="button"
                      role="option"
                      aria-selected={active}
                      onClick={() => {
                        saveIdentityState({ ...identityState, selected: option });
                        setIsIdentityOpen(false);
                      }}
                      className={`w-full h-8 rounded-xl px-2.5 text-left text-[12px] font-medium transition flex items-center justify-between ${
                        active ? 'bg-blue-50 text-blue-600' : 'text-gray-600 hover:bg-gray-50'
                      }`}
                    >
                      <span>{option}</span>
                      {active && <Check size={13} />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
          <input
            value={identityState.custom}
            onChange={(event) => saveIdentityState({ ...identityState, custom: event.target.value })}
            placeholder="如：大学同学"
            className={`h-8 w-32 rounded-full border border-gray-200 bg-white px-3 text-[12px] text-gray-700 outline-none transition focus:border-blue-300 focus:ring-2 focus:ring-blue-100 ${
              identityState.selected === '自定义' ? 'opacity-100' : 'pointer-events-none w-0 px-0 border-transparent opacity-0'
            }`}
            aria-label="我的身份"
          />
        </div>
        <h2 className="font-medium text-[13px] text-gray-800 tracking-wide">{chatName}</h2>
        {lifeContextLabel && (
          <span className="absolute left-1/2 top-9 -translate-x-1/2 whitespace-nowrap text-[10px] font-medium text-gray-400">
            正在和：{lifeContextLabel} 对话
          </span>
        )}
        <div className="absolute right-6 top-1/2 -translate-y-1/2 flex items-center gap-2 group">
          <span className={`text-[11px] font-medium ${contextSyncEnabled ? 'text-gray-600' : 'text-gray-400'}`}>
            {contextSyncEnabled ? '同步上下文' : '不入记忆'}
          </span>
          <button
            type="button"
            onClick={() => setContextSyncEnabled(!contextSyncEnabled)}
            className={`w-10 h-6 rounded-full p-0.5 transition-colors ${
              contextSyncEnabled ? 'bg-blue-500' : 'bg-gray-200'
            }`}
            aria-label="同步上下文开关"
          >
            <span
              className={`block w-5 h-5 bg-white rounded-full shadow-sm transition-transform ${
                contextSyncEnabled ? 'translate-x-4' : 'translate-x-0'
              }`}
            />
          </button>
          <div className="pointer-events-none absolute right-0 top-8 w-[210px] rounded-2xl border border-black/[0.06] bg-white/95 px-3 py-2 text-[11px] leading-relaxed text-gray-500 shadow-[0_10px_30px_rgba(15,23,42,0.10)] opacity-0 translate-y-1 transition group-hover:opacity-100 group-hover:translate-y-0">
            {contextSyncEnabled ? '开启后，本轮对话会进入记忆库。' : '关闭后，本轮对话只保留记录，不进入记忆库。'}
          </div>
        </div>
      </div>

      {/* Runtime State */}
      {shouldShowProviderWarning ? (
        <div className="bg-[#FFF8F8] border-b border-[#FFEBEB] px-8 py-2 flex justify-center sticky top-0 z-10">
          <p className="text-[12px] text-[#FF6B6B] font-medium tracking-wide">请先在配置页启用云端大模型配置，再开始对话。</p>
        </div>
      ) : null}
      {errorMessage && (
        <div className="bg-red-50 border-b border-red-100 px-8 py-2 flex justify-center sticky top-0 z-10">
          <p className="text-[12px] text-red-600 font-medium tracking-wide">{errorMessage}</p>
        </div>
      )}
      {/* Chat Area */}
      <div className="flex-1 overflow-y-auto p-10 flex flex-col items-center">
        <div className="max-w-3xl w-full flex flex-col gap-8">
          
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-32 text-center opacity-80">
              <div className="w-20 h-20 rounded-[24px] bg-white flex flex-col items-center justify-center mb-6 shadow-md border border-gray-100 overflow-hidden relative group">
                <div className="absolute inset-x-0 bottom-0 top-0 bg-gradient-to-t from-pink-100/50 to-transparent z-10 opacity-0 group-hover:opacity-100 transition-opacity duration-300 pointer-events-none" />
                <img 
                  src={assistantAvatarSrc} 
                  onError={(e) => { e.currentTarget.src = "https://images.unsplash.com/photo-1605568420105-ce2bf4749f50?auto=format&fit=crop&q=80&w=200&h=200"; }}
                  alt="AI 对话空状态"
                  className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-110" 
                />
              </div>
              <h3 className="text-[18px] font-bold text-gray-800 mb-2 tracking-wide">开始与 {chatName} 聊天</h3>
              <p className="text-[14px] text-gray-400 max-w-sm leading-relaxed">赛博{chatName}，在线聊天。</p>
            </div>
          ) : (
            messages.map(msg => (
              <div 
                key={msg.id} 
                className={`flex gap-4 w-full ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.role === 'assistant' && (
                  <div className="w-8 h-8 rounded-full flex items-center justify-center shrink-0 mt-1 shadow-sm overflow-hidden border border-gray-100">
                    <img 
                      src={assistantAvatarSrc} 
                      onError={(e) => { e.currentTarget.src = "https://images.unsplash.com/photo-1605568420105-ce2bf4749f50?auto=format&fit=crop&q=80&w=150&h=150"; }}
                      alt="AI 头像"
                      className="w-full h-full object-cover" 
                    />
                  </div>
                )}
                
                <div 
                  className={`max-w-[75%] px-5 py-3.5 text-[14px] leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-blue-500 text-white rounded-[18px] rounded-tr-[4px] shadow-sm'
                      : 'bg-[#F5F5F7] text-gray-800 rounded-[18px] rounded-tl-[4px] border border-gray-100/50 shadow-sm'
                  }`}
                >
                  <div className="whitespace-pre-wrap">{msg.content}</div>
                </div>
              </div>
            ))
          )}
          
          {isGenerating && (
            <div className="flex gap-4 w-full justify-start animate-pulse mt-2">
              <div className="w-8 h-8 rounded-full flex items-center justify-center shrink-0 mt-1 shadow-sm overflow-hidden border border-gray-100">
                <img 
                  src={assistantAvatarSrc} 
                  onError={(e) => { e.currentTarget.src = "https://images.unsplash.com/photo-1605568420105-ce2bf4749f50?auto=format&fit=crop&q=80&w=150&h=150"; }}
                  alt="AI 头像"
                  className="w-full h-full object-cover" 
                />
              </div>
              <div className="max-w-[75%] px-5 py-4 text-[14px] bg-[#F5F5F7] text-gray-400 rounded-[18px] rounded-tl-[4px] border border-gray-100/50 shadow-sm flex items-center">
                <div className="flex gap-1.5 items-center">
                  <div className="w-1.5 h-1.5 rounded-full bg-gray-300 animate-bounce" style={{ animationDelay: '0ms' }} />
                  <div className="w-1.5 h-1.5 rounded-full bg-gray-300 animate-bounce" style={{ animationDelay: '150ms' }} />
                  <div className="w-1.5 h-1.5 rounded-full bg-gray-300 animate-bounce" style={{ animationDelay: '300ms' }} />
                </div>
              </div>
            </div>
          )}

          <div ref={endOfMessagesRef} className="h-4" />
        </div>
      </div>

      {/* Input Area */}
      <div className="p-8 pt-0 mt-auto shrink-0 z-10 relative">
        <div className="max-w-[760px] mx-auto relative rounded-[24px] overflow-hidden p-[2px] group shadow-sm transition-shadow duration-300 hover:shadow-md">
          {/* Pink-white gradient animated border */}
          <div className="absolute inset-[-150%] animate-[spin_4s_linear_infinite] bg-[conic-gradient(from_0deg,transparent_0deg,#ffb6c1_120deg,#ffffff_240deg,transparent_360deg)] opacity-0 group-focus-within:opacity-100 transition-opacity duration-700" />
          <div className="absolute inset-[2px] bg-white rounded-[22px] z-0 border border-gray-100 group-focus-within:border-transparent transition-colors duration-500" />
          
          <div className="relative z-10 p-1 bg-transparent">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="输入你想对 AI 说的话……"
              className="w-full bg-transparent border-none outline-none focus:ring-0 p-4 pb-12 resize-none text-[14px] placeholder:text-gray-400"
              rows={1}
            />
            <div className="absolute right-3 bottom-3 flex items-center gap-3">
              <span className="text-[11px] text-gray-400 font-medium hidden sm:inline-block">回车发送</span>
              <button
                onClick={handleSend}
                disabled={!canSendMessage}
                className={`w-8 h-8 rounded-full flex items-center justify-center transition-all duration-300 ${
                  canSendMessage 
                    ? 'bg-gradient-to-tr from-pink-400 to-orange-400 hover:opacity-90 text-white shadow-sm hover:scale-105' 
                    : 'bg-gray-100 text-gray-300 cursor-not-allowed'
                }`}
              >
                <Send size={14} className="mr-[1px] mt-[1px]" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
