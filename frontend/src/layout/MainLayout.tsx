import React, { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  ClipboardCheck,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings,
  Sprout,
  Trash2,
  UserCircle,
} from 'lucide-react';
import { useAppContext } from '../store/AppContext';
import { ConversationSummary } from '../types';

export const MainLayout: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const {
    config,
    clearMessages,
    conversations,
    currentConversationId,
    refreshConversations,
    loadConversation,
    deleteConversation,
  } = useAppContext();
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    if (typeof window === 'undefined') return false;
    return localStorage.getItem('app_sidebar_collapsed') === '1';
  });

  const isConfigured = config.configured;
  const navItems = [
    { name: '对话', path: '/chat', icon: MessageSquare },
    { name: '做梦', path: '/dream', icon: Moon },
    { name: '成长', path: '/growth', icon: Sprout },
    { name: '评测', path: '/evaluation', icon: ClipboardCheck },
    { name: '人设', path: '/persona', icon: UserCircle },
    { name: '配置', path: '/config', icon: Settings },
  ];

  useEffect(() => {
    refreshConversations().catch(() => {});
  }, []);

  const formatConversationTime = (value: string) => {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const openConversation = async (conversationId: string) => {
    if (location.pathname.startsWith('/evaluation')) {
      navigate(`/evaluation?conversation_id=${encodeURIComponent(conversationId)}`);
      return;
    }
    await loadConversation(conversationId);
    navigate('/chat');
  };

  const removeConversation = async () => {
    if (!deleteTarget || isDeleting) return;
    setIsDeleting(true);
    try {
      await deleteConversation(deleteTarget.conversation_id);
      setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  const toggleSidebar = () => {
    setSidebarCollapsed((current) => {
      const next = !current;
      localStorage.setItem('app_sidebar_collapsed', next ? '1' : '0');
      return next;
    });
  };

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-white relative z-10 selection:bg-pink-100 md:flex-row">
      <aside
        className={`hidden shrink-0 bg-[#F5F5F7] border-r border-[#E5E5E5] flex-col pt-5 pb-6 z-10 select-none transition-[width,opacity,border-color] duration-200 md:flex ${
          sidebarCollapsed ? 'w-0 overflow-hidden border-r-0 opacity-0 pointer-events-none' : 'w-[260px]'
        }`}
      >
        <div className="shrink-0 px-3">
          <div className="px-2 flex items-center justify-between mb-6 mt-3 relative h-8 w-full">
            <div className="relative w-20 h-4 flex items-center">
              <div className="absolute left-0 w-8 h-3.5 bg-gradient-to-r from-blue-400 opacity-70 rounded-full mix-blend-multiply blur-[0.5px]" />
              <div className="absolute left-[14px] w-8 h-3.5 bg-gradient-to-r from-pink-400 opacity-70 rounded-full mix-blend-multiply blur-[0.5px]" />
              <div className="absolute left-[28px] w-8 h-3.5 bg-gradient-to-r from-orange-300 opacity-70 rounded-full mix-blend-multiply blur-[0.5px]" />
              <div className="absolute left-[10px] top-1/2 -translate-y-1/2 w-1.5 h-1.5 bg-white rounded-full shadow-[0_0_4px_rgba(255,255,255,1)]" />
              <div className="absolute left-[24px] top-1/2 -translate-y-1/2 w-1 h-1 bg-white rounded-full shadow-[0_0_4px_rgba(255,255,255,0.8)]" />
              <div className="absolute left-[38px] top-1/2 -translate-y-1/2 w-1.5 h-1.5 bg-white rounded-full shadow-[0_0_4px_rgba(255,255,255,1)]" />
            </div>
            <button
              type="button"
              onClick={toggleSidebar}
              className="flex h-8 w-8 items-center justify-center rounded-[8px] text-gray-500 hover:bg-black/[0.05] hover:text-gray-900"
              aria-label="收起侧边栏"
              title="收起侧边栏"
            >
              <PanelLeftClose size={17} />
            </button>
          </div>

          <div className="px-2 mb-8">
            <h1 className="text-[14px] font-bold text-gray-800 tracking-wide px-2">AI Dream V1.3</h1>
          </div>

          <div className="space-y-1">
            {navItems.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2 rounded-[8px] transition-colors duration-200 ${
                    isActive
                      ? 'bg-[#E3E3E3] text-black font-semibold'
                      : 'text-gray-600 hover:bg-black/[0.04] text-[14px] font-medium'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <item.icon
                      size={16}
                      strokeWidth={isActive ? 2.5 : 2}
                      className={isActive ? 'text-blue-500' : 'text-gray-500'}
                    />
                    <span className="text-[13px]">{item.name}</span>
                  </>
                )}
              </NavLink>
            ))}
          </div>

          <div className="mx-auto my-3 h-px w-4/5 bg-black/[0.06]" />

          <div className="px-2 mb-1">
            <button
              onClick={() => {
                clearMessages();
                navigate('/chat');
              }}
              className="w-full flex items-center gap-2 px-3 py-1.5 rounded-[8px] hover:bg-black/[0.04] text-[13px] text-gray-600 font-semibold transition-colors"
            >
              <Plus size={15} className="text-gray-500" />
              新建对话
            </button>
          </div>
        </div>

        <div className="flex-1 min-h-0 px-3 mt-2 overflow-hidden flex flex-col">
          <div className="px-5 mb-1 text-[11px] text-gray-400 font-semibold shrink-0">对话记录</div>
          <div className="flex-1 min-h-0 overflow-y-auto no-scrollbar pr-1 pb-3">
            <div className="space-y-1 px-2">
              {conversations.length === 0 ? (
                <div className="px-3 py-2 text-[12px] text-gray-400">暂无记录</div>
              ) : (
                conversations.map((conversation) => {
                  const isCurrent = currentConversationId === conversation.conversation_id;
                  return (
                    <div
                      key={conversation.conversation_id}
                      className={`group flex items-start gap-1 rounded-[8px] transition-colors ${
                        isCurrent ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-500 hover:bg-black/[0.04]'
                      }`}
                    >
                      <button
                        onClick={() => openConversation(conversation.conversation_id)}
                        className="min-w-0 flex-1 text-left px-3 py-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[12px] font-medium truncate">{conversation.title}</span>
                          <span className="text-[10px] text-gray-400 shrink-0">
                            {formatConversationTime(conversation.updated_at || conversation.created_at)}
                          </span>
                        </div>
                      </button>
                      <button
                        onClick={() => setDeleteTarget(conversation)}
                        className="mt-2 mr-2 w-6 h-6 rounded-md flex items-center justify-center text-gray-300 hover:text-red-500 hover:bg-red-50 opacity-0 group-hover:opacity-100 transition"
                        aria-label="删除对话"
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>

        <div className="px-4 mt-auto">
          <div className="p-3 bg-black/[0.03] rounded-xl flex items-center gap-2">
            <div
              className={`w-2 h-2 rounded-full ${
                isConfigured ? 'bg-[#27C93F] shadow-[0_0_8px_rgba(39,201,63,0.5)]' : 'bg-gray-300'
              }`}
            />
            <span className="text-[11px] font-medium text-gray-500">
              {isConfigured ? `${config.activeProviderName || '模型'} 已连接` : '未配置'}
            </span>
          </div>
        </div>
      </aside>

      {sidebarCollapsed && (
        <button
          type="button"
          onClick={toggleSidebar}
          className="fixed left-3 top-1/2 z-40 hidden h-9 w-9 -translate-y-1/2 items-center justify-center rounded-[9px] border border-black/[0.08] bg-white/90 text-gray-600 shadow-sm backdrop-blur transition hover:bg-white hover:text-gray-950 md:flex"
          aria-label="展开侧边栏"
          title="展开侧边栏"
        >
          <PanelLeftOpen size={17} />
        </button>
      )}

      <header className="shrink-0 border-b border-black/[0.06] bg-[#F5F5F7] px-4 pt-3 md:hidden">
        <div className="flex h-9 items-center justify-between">
          <div className="text-[14px] font-bold text-gray-800">AI Dream V1.3</div>
          <button
            onClick={() => {
              clearMessages();
              navigate('/chat');
            }}
            className="flex h-8 w-8 items-center justify-center rounded-[8px] text-gray-500 hover:bg-black/[0.05]"
            aria-label="新建对话"
          >
            <Plus size={17} />
          </button>
        </div>
        <nav className="no-scrollbar flex gap-1 overflow-x-auto pb-3">
          {navItems.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              className={({ isActive }) =>
                `flex shrink-0 items-center gap-1.5 rounded-[8px] px-3 py-2 text-[12px] font-semibold ${
                  isActive ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-500'
                }`
              }
            >
              <item.icon size={14} />
              {item.name}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="flex-1 min-h-0 flex flex-col relative overflow-hidden bg-white">
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <Outlet />
        </div>
      </main>

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/20 backdrop-blur-[2px]">
          <div className="w-[360px] rounded-[22px] bg-white border border-black/[0.06] shadow-[0_20px_60px_rgba(15,23,42,0.18)] p-6">
            <div className="w-10 h-10 rounded-2xl bg-red-50 text-red-500 flex items-center justify-center mb-4">
              <Trash2 size={18} />
            </div>
            <h3 className="text-[17px] font-semibold text-gray-900">删除这条对话？</h3>
            <p className="mt-2 text-[13px] leading-relaxed text-gray-500">
              删除后，这条对话记录和已同步的上下文记忆都会一起移除。
            </p>
            <div className="mt-4 rounded-2xl bg-gray-50 border border-gray-100 px-4 py-3">
              <div className="text-[13px] font-medium text-gray-700 truncate">{deleteTarget.title}</div>
              <div className="mt-1 text-[12px] text-gray-400 truncate">{deleteTarget.preview}</div>
            </div>
            <div className="mt-6 flex justify-end gap-2">
              <button
                onClick={() => setDeleteTarget(null)}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl text-[13px] font-medium text-gray-500 hover:bg-gray-100 transition disabled:opacity-50"
              >
                取消
              </button>
              <button
                onClick={removeConversation}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl bg-red-500 text-white text-[13px] font-medium hover:bg-red-600 transition disabled:opacity-50"
              >
                {isDeleting ? '删除中...' : '确认删除'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
