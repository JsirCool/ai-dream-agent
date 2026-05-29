import React from 'react';
import { GitBranch } from 'lucide-react';
import { LifeTreePanel } from './config/LifeTreePanel';

export const Growth: React.FC = () => (
  <div className="flex-1 min-h-0 overflow-hidden bg-[#FAFAFC] p-2 lg:p-3 relative z-10">
    <div className="flex h-full min-h-0 flex-col gap-2">
      <header className="flex h-9 shrink-0 items-center gap-2 border-b border-black/[0.06] pb-2">
        <GitBranch size={16} className="text-gray-500" />
        <h1 className="text-[20px] font-bold tracking-tight text-black">成长</h1>
        <span className="text-[12px] font-semibold text-gray-500">V1.3 定向成长</span>
      </header>

      <div className="min-h-0 flex-1 overflow-hidden">
        <LifeTreePanel />
      </div>
    </div>
  </div>
);
