import { LifeBranch, LifeNode } from '../../types';

const compact = (text: string, maxLength: number) => {
  const normalized = text.replace(/\s+/g, ' ').trim();
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength - 1)}…` : normalized;
};

export const buildLifeNodeEvidenceQuery = (node: LifeNode, branch?: LifeBranch | null): string => {
  const parts = [
    node.age_label,
    node.stage_key,
    node.milestone_name,
    node.stage_biography,
    branch?.fork_reason || '',
  ].filter(Boolean);
  return compact(parts.join(' '), 260);
};

export const buildLifeNodeEvidenceSummary = ({
  memoryCount,
  knowledgeCount,
  loading,
}: {
  memoryCount: number;
  knowledgeCount: number;
  loading: boolean;
}): string => {
  if (loading) return '正在读取当前节点的记忆和知识范围';
  if (memoryCount === 0 && knowledgeCount === 0) return '当前节点还没有可调用记忆或知识证据';
  return `可调用 ${memoryCount} 条节点记忆，命中 ${knowledgeCount} 条知识证据`;
};
