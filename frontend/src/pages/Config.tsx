import React, { useState } from 'react';
import { BookOpen, Cpu, Layers3 } from 'lucide-react';
import { KnowledgeBaseManager } from './config/KnowledgeBaseManager';
import { ModelConfigPanel } from './config/ModelConfigPanel';
import { SkillManagementPanel } from './config/SkillManagementPanel';

type ConfigTab = 'models' | 'knowledge' | 'skills';

export const Config: React.FC = () => {
  const [tab, setTab] = useState<ConfigTab>(() => {
    const saved = localStorage.getItem('app_config_tab');
    if (saved === 'knowledge' || saved === 'skills') return saved;
    return 'models';
  });

  const switchTab = (next: ConfigTab) => {
    setTab(next);
    localStorage.setItem('app_config_tab', next);
  };

  return (
    <div className="flex-1 overflow-hidden bg-[#FAFAFC] p-6 lg:p-8 relative z-10">
      <div className="h-full min-h-0 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 border-b border-black/[0.06] pb-3">
          <button
            onClick={() => switchTab('models')}
            className={`inline-flex h-10 items-center gap-2 rounded-[8px] px-3 text-[13px] font-semibold ${
              tab === 'models' ? 'bg-black text-white' : 'text-gray-600 hover:bg-black/[0.04]'
            }`}
          >
            <Cpu size={16} /> 模型配置
          </button>
          <button
            onClick={() => switchTab('knowledge')}
            className={`inline-flex h-10 items-center gap-2 rounded-[8px] px-3 text-[13px] font-semibold ${
              tab === 'knowledge' ? 'bg-black text-white' : 'text-gray-600 hover:bg-black/[0.04]'
            }`}
          >
            <BookOpen size={16} /> 知识库管理
          </button>
          <button
            onClick={() => switchTab('skills')}
            className={`inline-flex h-10 items-center gap-2 rounded-[8px] px-3 text-[13px] font-semibold ${
              tab === 'skills' ? 'bg-black text-white' : 'text-gray-600 hover:bg-black/[0.04]'
            }`}
          >
            <Layers3 size={16} /> skill管理
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-hidden">
          {tab === 'models' && <ModelConfigPanel />}
          {tab === 'knowledge' && <KnowledgeBaseManager />}
          {tab === 'skills' && <SkillManagementPanel />}
        </div>
      </div>
    </div>
  );
};
