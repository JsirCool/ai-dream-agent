import React, { createContext, Dispatch, SetStateAction, useContext, useEffect, useState } from 'react';
import { api } from '../lib/api';
import {
  AppletConfig,
  ChatMessage,
  ConversationRecord,
  ConversationSummary,
  ConversationTrace,
  DreamRun,
  LifeSelection,
  ModelSettings,
  PersonaData,
  PersonaDistillationRun,
  PersonaInsightsDetail,
  PersonaInsightsResult
} from '../types';

export type DreamStep = 'orient' | 'process' | 'patch' | 'result';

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
  personaDraftName: string;
  setPersonaDraftName: Dispatch<SetStateAction<string>>;
  personaDraftInfo: string;
  setPersonaDraftInfo: Dispatch<SetStateAction<string>>;
  personaDraftHistory: string;
  setPersonaDraftHistory: Dispatch<SetStateAction<string>>;
  personaCurrentRun: PersonaDistillationRun | null;
  setPersonaCurrentRun: Dispatch<SetStateAction<PersonaDistillationRun | null>>;
  personaImportedFileName: string;
  setPersonaImportedFileName: Dispatch<SetStateAction<string>>;
  personaIsGenerating: boolean;
  setPersonaIsGenerating: Dispatch<SetStateAction<boolean>>;
  personaSaveSuccess: boolean;
  setPersonaSaveSuccess: Dispatch<SetStateAction<boolean>>;
  personaErrorMessage: string;
  setPersonaErrorMessage: Dispatch<SetStateAction<string>>;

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
  lifeSelection: LifeSelection;
  setLifeSelection: (selection: LifeSelection) => void;

  dreamStep: DreamStep;
  setDreamStep: Dispatch<SetStateAction<DreamStep>>;
  dreamRunDate: string;
  setDreamRunDate: Dispatch<SetStateAction<string>>;
  dreamSelectedIds: string[];
  setDreamSelectedIds: Dispatch<SetStateAction<string[]>>;
  dreamExpandedConversationId: string;
  setDreamExpandedConversationId: Dispatch<SetStateAction<string>>;
  dreamCuratorNote: string;
  setDreamCuratorNote: Dispatch<SetStateAction<string>>;
  dreamActiveRun: DreamRun | null;
  setDreamActiveRun: Dispatch<SetStateAction<DreamRun | null>>;
  dreamIsProcessing: boolean;
  setDreamIsProcessing: Dispatch<SetStateAction<boolean>>;
  dreamMessage: string;
  setDreamMessage: Dispatch<SetStateAction<string>>;
  dreamError: string;
  setDreamError: Dispatch<SetStateAction<string>>;
}

const defaultContext: AppContextType = {
  config: { configured: false, activeProviderName: '', modelName: '', chatRuntime: 'unknown', healthLoaded: false },
  modelSettings: { providers: [], active_provider: null },
  refreshModelSettings: async () => {},
  persona: { name: '', personalInfo: '', dialogueHistory: '' },
  setPersona: () => {},
  personaResult: null,
  setPersonaResult: () => {},
  personaInsights: null,
  setPersonaInsights: () => {},
  personaDraftName: '',
  setPersonaDraftName: () => {},
  personaDraftInfo: '',
  setPersonaDraftInfo: () => {},
  personaDraftHistory: '',
  setPersonaDraftHistory: () => {},
  personaCurrentRun: null,
  setPersonaCurrentRun: () => {},
  personaImportedFileName: '',
  setPersonaImportedFileName: () => {},
  personaIsGenerating: false,
  setPersonaIsGenerating: () => {},
  personaSaveSuccess: false,
  setPersonaSaveSuccess: () => {},
  personaErrorMessage: '',
  setPersonaErrorMessage: () => {},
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
  lifeSelection: { treeId: '', branchId: '', nodeId: '' },
  setLifeSelection: () => {},
  dreamStep: 'orient',
  setDreamStep: () => {},
  dreamRunDate: '',
  setDreamRunDate: () => {},
  dreamSelectedIds: [],
  setDreamSelectedIds: () => {},
  dreamExpandedConversationId: '',
  setDreamExpandedConversationId: () => {},
  dreamCuratorNote: '',
  setDreamCuratorNote: () => {},
  dreamActiveRun: null,
  setDreamActiveRun: () => {},
  dreamIsProcessing: false,
  setDreamIsProcessing: () => {},
  dreamMessage: '',
  setDreamMessage: () => {},
  dreamError: '',
  setDreamError: () => {},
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

const today = () => {
  const date = new Date();
  const month = `${date.getMonth() + 1}`.padStart(2, '0');
  const day = `${date.getDate()}`.padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
};

const createPersistentStateSetter = <T,>(
  setState: Dispatch<SetStateAction<T>>,
  key: string,
): Dispatch<SetStateAction<T>> => (value) => {
  setState((prev) => {
    const next = typeof value === 'function' ? (value as (prevState: T) => T)(prev) : value;
    localStorage.setItem(key, JSON.stringify(next));
    return next;
  });
};

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [modelSettings, setModelSettings] = useState<ModelSettings>({ providers: [], active_provider: null });
  const [chatRuntime, setChatRuntime] = useState<AppletConfig['chatRuntime']>('unknown');
  const [healthLoaded, setHealthLoaded] = useState(false);
  const [persona, setPersonaState] = useState<PersonaData>(() => loadFromLocal('app_persona', { name: '', personalInfo: '', dialogueHistory: '' }));
  const [personaResult, setPersonaResultState] = useState<PersonaInsightsResult | null>(() => loadFromLocal('app_persona_result', null));
  const [personaInsights, setPersonaInsightsState] = useState<PersonaInsightsDetail | null>(() => loadFromLocal('app_persona_insights', null));
  const [personaDraftNameState, setPersonaDraftNameState] = useState<string>(() => loadFromLocal('app_persona_draft_name', persona.name));
  const [personaDraftInfoState, setPersonaDraftInfoState] = useState<string>(() => loadFromLocal('app_persona_draft_info', persona.personalInfo));
  const [personaDraftHistoryState, setPersonaDraftHistoryState] = useState<string>(() => loadFromLocal('app_persona_draft_history', persona.dialogueHistory));
  const [personaCurrentRunState, setPersonaCurrentRunState] = useState<PersonaDistillationRun | null>(() => loadFromLocal('app_persona_current_run', null));
  const [personaImportedFileNameState, setPersonaImportedFileNameState] = useState<string>(() => loadFromLocal('app_persona_imported_file_name', ''));
  const [personaIsGeneratingState, setPersonaIsGeneratingState] = useState<boolean>(() => loadFromLocal('app_persona_is_generating', false));
  const [personaSaveSuccessState, setPersonaSaveSuccessState] = useState<boolean>(() => loadFromLocal('app_persona_save_success', false));
  const [personaErrorMessageState, setPersonaErrorMessageState] = useState<string>(() => loadFromLocal('app_persona_error_message', ''));
  const [messages, setMessagesState] = useState<ChatMessage[]>(() => loadFromLocal('app_messages', []));
  const [contextSyncEnabled, setContextSyncEnabledState] = useState<boolean>(() => loadFromLocal('app_context_sync_enabled', true));
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [currentConversationId, setCurrentConversationIdState] = useState<string | null>(() => loadFromLocal('app_current_conversation_id', null));
  const [lifeSelectionState, setLifeSelectionState] = useState<LifeSelection>(() => loadFromLocal('app_life_selection', { treeId: '', branchId: '', nodeId: '' }));
  const [dreamStepState, setDreamStepState] = useState<DreamStep>('orient');
  const [dreamRunDateState, setDreamRunDateState] = useState<string>(() => loadFromLocal('app_dream_run_date', today()));
  const [dreamSelectedIdsState, setDreamSelectedIdsState] = useState<string[]>(() => loadFromLocal('app_dream_selected_ids', []));
  const [dreamExpandedConversationIdState, setDreamExpandedConversationIdState] = useState<string>(() => loadFromLocal('app_dream_expanded_conversation_id', ''));
  const [dreamCuratorNoteState, setDreamCuratorNoteState] = useState<string>(() => loadFromLocal('app_dream_curator_note', ''));
  const [dreamActiveRunState, setDreamActiveRunState] = useState<DreamRun | null>(() => loadFromLocal('app_dream_active_run', null));
  const [dreamIsProcessingState, setDreamIsProcessingState] = useState<boolean>(() => loadFromLocal('app_dream_is_processing', false));
  const [dreamMessageState, setDreamMessageState] = useState<string>(() => loadFromLocal('app_dream_message', ''));
  const [dreamErrorState, setDreamErrorState] = useState<string>(() => loadFromLocal('app_dream_error', ''));

  const refreshHealthStatus = async () => {
    try {
      const health = await api<{
        chat_runtime?: AppletConfig['chatRuntime'];
      }>('/api/health');
      setChatRuntime(health.chat_runtime || 'unknown');
    } catch {
      setChatRuntime('unknown');
    } finally {
      setHealthLoaded(true);
    }
  };

  const refreshModelSettings = async () => {
    const settings = await api<ModelSettings>('/api/settings/models');
    setModelSettings(settings);
    void refreshHealthStatus();
  };

  useEffect(() => {
    refreshModelSettings().catch(() => {
      setModelSettings({ providers: [], active_provider: null });
      setChatRuntime('unknown');
      setHealthLoaded(true);
    });
  }, []);

  const config: AppletConfig = {
    configured: !!modelSettings.active_provider?.configured,
    activeProviderName: modelSettings.active_provider?.display_name || '',
    modelName: modelSettings.active_provider?.model || '',
    chatRuntime,
    healthLoaded,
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

  const setLifeSelection = (selection: LifeSelection) => {
    setLifeSelectionState(selection);
    localStorage.setItem('app_life_selection', JSON.stringify(selection));
  };

  const setPersonaDraftName = createPersistentStateSetter(setPersonaDraftNameState, 'app_persona_draft_name');
  const setPersonaDraftInfo = createPersistentStateSetter(setPersonaDraftInfoState, 'app_persona_draft_info');
  const setPersonaDraftHistory = createPersistentStateSetter(setPersonaDraftHistoryState, 'app_persona_draft_history');
  const setPersonaCurrentRun = createPersistentStateSetter(setPersonaCurrentRunState, 'app_persona_current_run');
  const setPersonaImportedFileName = createPersistentStateSetter(setPersonaImportedFileNameState, 'app_persona_imported_file_name');
  const setPersonaIsGenerating = createPersistentStateSetter(setPersonaIsGeneratingState, 'app_persona_is_generating');
  const setPersonaSaveSuccess = createPersistentStateSetter(setPersonaSaveSuccessState, 'app_persona_save_success');
  const setPersonaErrorMessage = createPersistentStateSetter(setPersonaErrorMessageState, 'app_persona_error_message');

  const setDreamStep = setDreamStepState;
  const setDreamRunDate = createPersistentStateSetter(setDreamRunDateState, 'app_dream_run_date');
  const setDreamSelectedIds = createPersistentStateSetter(setDreamSelectedIdsState, 'app_dream_selected_ids');
  const setDreamExpandedConversationId = createPersistentStateSetter(setDreamExpandedConversationIdState, 'app_dream_expanded_conversation_id');
  const setDreamCuratorNote = createPersistentStateSetter(setDreamCuratorNoteState, 'app_dream_curator_note');
  const setDreamActiveRun = createPersistentStateSetter(setDreamActiveRunState, 'app_dream_active_run');
  const setDreamIsProcessing = createPersistentStateSetter(setDreamIsProcessingState, 'app_dream_is_processing');
  const setDreamMessage = createPersistentStateSetter(setDreamMessageState, 'app_dream_message');
  const setDreamError = createPersistentStateSetter(setDreamErrorState, 'app_dream_error');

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
      personaDraftName: personaDraftNameState, setPersonaDraftName,
      personaDraftInfo: personaDraftInfoState, setPersonaDraftInfo,
      personaDraftHistory: personaDraftHistoryState, setPersonaDraftHistory,
      personaCurrentRun: personaCurrentRunState, setPersonaCurrentRun,
      personaImportedFileName: personaImportedFileNameState, setPersonaImportedFileName,
      personaIsGenerating: personaIsGeneratingState, setPersonaIsGenerating,
      personaSaveSuccess: personaSaveSuccessState, setPersonaSaveSuccess,
      personaErrorMessage: personaErrorMessageState, setPersonaErrorMessage,
      messages, addMessage, setMessages, clearMessages,
      contextSyncEnabled, setContextSyncEnabled,
      conversations, currentConversationId, setCurrentConversationId,
      refreshConversations, loadConversation, deleteConversation,
      lifeSelection: lifeSelectionState, setLifeSelection,
      dreamStep: dreamStepState, setDreamStep,
      dreamRunDate: dreamRunDateState, setDreamRunDate,
      dreamSelectedIds: dreamSelectedIdsState, setDreamSelectedIds,
      dreamExpandedConversationId: dreamExpandedConversationIdState, setDreamExpandedConversationId,
      dreamCuratorNote: dreamCuratorNoteState, setDreamCuratorNote,
      dreamActiveRun: dreamActiveRunState, setDreamActiveRun,
      dreamIsProcessing: dreamIsProcessingState, setDreamIsProcessing,
      dreamMessage: dreamMessageState, setDreamMessage,
      dreamError: dreamErrorState, setDreamError
    }}>
      {children}
    </AppContext.Provider>
  );
};

export const useAppContext = () => useContext(AppContext);
