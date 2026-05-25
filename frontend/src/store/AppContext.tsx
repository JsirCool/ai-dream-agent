import React, { createContext, useContext, useEffect, useState } from 'react';
import { api } from '../lib/api';
import {
  AppletConfig,
  ChatMessage,
  ConversationRecord,
  ConversationSummary,
  ConversationTrace,
  ModelSettings,
  PersonaData,
  PersonaInsightsDetail,
  PersonaInsightsResult
} from '../types';

interface AppContextType {
  config: AppletConfig;
  modelSettings: ModelSettings;
  refreshModelSettings: () => Promise<void>;
  
  persona: PersonaData;
  setPersona: (persona: PersonaData) => void;
  
  personaResult: PersonaInsightsResult | null;
  setPersonaResult: (result: PersonaInsightsResult | null) => void;
  
  personaInsights: PersonaInsightsDetail | null;
  setPersonaInsights: (insights: PersonaInsightsDetail | null) => void;

  messages: ChatMessage[];
  addMessage: (msg: ChatMessage) => void;
  setMessages: (messages: ChatMessage[]) => void;
  clearMessages: () => void;
  contextSyncEnabled: boolean;
  setContextSyncEnabled: (enabled: boolean) => void;
  conversations: ConversationSummary[];
  currentConversationId: string | null;
  setCurrentConversationId: (conversationId: string | null) => void;
  refreshConversations: () => Promise<void>;
  loadConversation: (conversationId: string) => Promise<void>;
  deleteConversation: (conversationId: string) => Promise<void>;
}

const defaultContext: AppContextType = {
  config: { configured: false, activeProviderName: '', modelName: '' },
  modelSettings: { providers: [], active_provider: null },
  refreshModelSettings: async () => {},
  persona: { name: '', personalInfo: '', dialogueHistory: '' },
  setPersona: () => {},
  personaResult: null,
  setPersonaResult: () => {},
  personaInsights: null,
  setPersonaInsights: () => {},
  messages: [],
  addMessage: () => {},
  setMessages: () => {},
  clearMessages: () => {},
  contextSyncEnabled: true,
  setContextSyncEnabled: () => {},
  conversations: [],
  currentConversationId: null,
  setCurrentConversationId: () => {},
  refreshConversations: async () => {},
  loadConversation: async () => {},
  deleteConversation: async () => {},
};

const AppContext = createContext<AppContextType>(defaultContext);

const loadFromLocal = <T,>(key: string, fallback: T): T => {
  try {
    const item = localStorage.getItem(key);
    return item ? JSON.parse(item) : fallback;
  } catch {
    return fallback;
  }
};

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [modelSettings, setModelSettings] = useState<ModelSettings>({ providers: [], active_provider: null });
  const [persona, setPersonaState] = useState<PersonaData>(() => loadFromLocal('app_persona', { name: '', personalInfo: '', dialogueHistory: '' }));
  const [personaResult, setPersonaResultState] = useState<PersonaInsightsResult | null>(() => loadFromLocal('app_persona_result', null));
  const [personaInsights, setPersonaInsightsState] = useState<PersonaInsightsDetail | null>(() => loadFromLocal('app_persona_insights', null));
  const [messages, setMessagesState] = useState<ChatMessage[]>(() => loadFromLocal('app_messages', []));
  const [contextSyncEnabled, setContextSyncEnabledState] = useState<boolean>(() => loadFromLocal('app_context_sync_enabled', true));
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [currentConversationId, setCurrentConversationIdState] = useState<string | null>(() => loadFromLocal('app_current_conversation_id', null));

  const refreshModelSettings = async () => {
    const settings = await api<ModelSettings>('/api/settings/models');
    setModelSettings(settings);
  };

  useEffect(() => {
    refreshModelSettings().catch(() => {
      setModelSettings({ providers: [], active_provider: null });
    });
  }, []);

  const config: AppletConfig = {
    configured: !!modelSettings.active_provider?.configured,
    activeProviderName: modelSettings.active_provider?.display_name || '',
    modelName: modelSettings.active_provider?.model || '',
  };

  const setPersona = (p: PersonaData) => {
    setPersonaState(p);
    localStorage.setItem('app_persona', JSON.stringify(p));
  };

  const setPersonaResult = (r: PersonaInsightsResult | null) => {
    setPersonaResultState(r);
    localStorage.setItem('app_persona_result', JSON.stringify(r));
  };

  const setPersonaInsights = (i: PersonaInsightsDetail | null) => {
    setPersonaInsightsState(i);
    localStorage.setItem('app_persona_insights', JSON.stringify(i));
  };

  const addMessage = (msg: ChatMessage) => {
    setMessagesState((prev) => {
      const next = [...prev, msg];
      localStorage.setItem('app_messages', JSON.stringify(next));
      return next;
    });
  };

  const setMessages = (next: ChatMessage[]) => {
    setMessagesState(next);
    localStorage.setItem('app_messages', JSON.stringify(next));
  };

  const setCurrentConversationId = (conversationId: string | null) => {
    setCurrentConversationIdState(conversationId);
    if (conversationId) {
      localStorage.setItem('app_current_conversation_id', JSON.stringify(conversationId));
    } else {
      localStorage.removeItem('app_current_conversation_id');
    }
  };

  const clearMessages = () => {
    setMessagesState([]);
    localStorage.removeItem('app_messages');
    setCurrentConversationId(null);
  };

  const setContextSyncEnabled = (enabled: boolean) => {
    setContextSyncEnabledState(enabled);
    localStorage.setItem('app_context_sync_enabled', JSON.stringify(enabled));
  };

  const toChatMessages = (trace: ConversationTrace): ChatMessage[] => (
    trace.messages
      .filter((message) => message.role === 'user' || message.role === 'assistant')
      .map((message) => ({
        id: message.message_id,
        role: message.role as 'user' | 'assistant',
        content: message.content,
        createdAt: Date.parse(message.created_at) || Date.now(),
      }))
  );

  const summarizeConversation = (record: ConversationRecord, trace?: ConversationTrace): ConversationSummary => {
    const firstUser = trace?.messages.find((message) => message.role === 'user')?.content.trim();
    const firstAssistant = trace?.messages.find((message) => message.role === 'assistant')?.content.trim();
    return {
      ...record,
      title: firstUser ? firstUser.slice(0, 28) : '未命名对话',
      preview: firstAssistant ? firstAssistant.slice(0, 34) : record.status,
    };
  };

  const refreshConversations = async () => {
    const data = await api<{ conversations: ConversationRecord[] }>('/api/conversations');
    const recent = data.conversations.slice(0, 12);
    const summaries = await Promise.all(
      recent.map(async (record) => {
        try {
          const trace = await api<ConversationTrace>(`/api/conversations/${encodeURIComponent(record.conversation_id)}/trace`);
          return summarizeConversation(record, trace);
        } catch {
          return summarizeConversation(record);
        }
      })
    );
    setConversations(summaries);
  };

  const loadConversation = async (conversationId: string) => {
    const trace = await api<ConversationTrace>(`/api/conversations/${encodeURIComponent(conversationId)}/trace`);
    setMessages(toChatMessages(trace));
    setCurrentConversationId(conversationId);
    if (typeof trace.conversation.context_sync_enabled === 'boolean') {
      setContextSyncEnabled(trace.conversation.context_sync_enabled);
    }
  };

  const deleteConversation = async (conversationId: string) => {
    await api(`/api/conversations/${encodeURIComponent(conversationId)}`, { method: 'DELETE' });
    setConversations((prev) => prev.filter((conversation) => conversation.conversation_id !== conversationId));
    if (currentConversationId === conversationId) {
      clearMessages();
    }
  };

  return (
    <AppContext.Provider value={{
      config, modelSettings, refreshModelSettings,
      persona, setPersona,
      personaResult, setPersonaResult,
      personaInsights, setPersonaInsights,
      messages, addMessage, setMessages, clearMessages,
      contextSyncEnabled, setContextSyncEnabled,
      conversations, currentConversationId, setCurrentConversationId,
      refreshConversations, loadConversation, deleteConversation
    }}>
      {children}
    </AppContext.Provider>
  );
};

export const useAppContext = () => useContext(AppContext);
