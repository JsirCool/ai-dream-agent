import React from 'react';
import { Library } from 'lucide-react';
import { KnowledgePackPanel } from './KnowledgePackPanel';

export const KnowledgeBaseManager: React.FC = () => {
  return (
    <div className="h-full min-h-0 grid grid-rows-[auto_1fr] gap-4">
      <div>
        <h1 className="text-[24px] font-bold tracking-tight text-black">知识库管理</h1>
        <div className="mt-3 flex flex-wrap gap-2">
          <div className="inline-flex h-10 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white">
            <Library size={16} /> 知识包
          </div>
        </div>
      </div>

      <div className="min-h-0 overflow-hidden">
        <KnowledgePackPanel />
      </div>
    </div>
  );
};
