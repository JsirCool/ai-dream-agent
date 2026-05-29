import { LifeBranch, LifeNode, LifeSelection } from '../../types';

export type LifeGenerationAction = 'next' | 'to_work';

export interface LifeStageSeed {
  stageKey: string;
  ageYears: number;
  ageLabel: string;
  milestoneName: string;
}

export interface LifeGenerationPreview {
  targetStages: LifeStageSeed[];
  futureNodeCount: number;
  requiresOverwriteConfirmation: boolean;
  contextSources: string[];
  outputs: string[];
}

export const LIFE_STAGE_SEQUENCE: LifeStageSeed[] = [
  { stageKey: 'childhood', ageYears: 6, ageLabel: '幼年', milestoneName: '基础性格形成' },
  { stageKey: 'middle_school', ageYears: 13, ageLabel: '中学', milestoneName: '兴趣与同伴关系变化' },
  { stageKey: 'high_school', ageYears: 16, ageLabel: '高中', milestoneName: '方向选择压力' },
  { stageKey: 'college', ageYears: 19, ageLabel: '大学', milestoneName: '专业与身份探索' },
  { stageKey: 'early_career', ageYears: 23, ageLabel: '工作', milestoneName: '工作路径启动' },
];

export const buildLifeSelection = (node: LifeNode, branch?: LifeBranch | null): LifeSelection => ({
  treeId: node.tree_id,
  branchId: node.branch_id,
  nodeId: node.node_id,
  branchRole: branch?.branch_role || '',
  branchName: branch?.branch_name || '',
  forkReason: branch?.fork_reason || '',
  ageLabel: node.age_label,
  ageYears: node.age_years,
  stageKey: node.stage_key,
  milestoneName: node.milestone_name,
});

export const formatBranchRole = (role?: string) => (role === 'main' ? '主分支' : '模拟分支');

export const formatLifeSelectionLabel = (selection: LifeSelection) => {
  if (!selection.nodeId) return '';
  const branch = formatBranchRole(selection.branchRole);
  const stage = selection.ageLabel || selection.stageKey || '未知阶段';
  const milestone = selection.milestoneName ? ` / ${selection.milestoneName}` : '';
  const age = typeof selection.ageYears === 'number' ? ` · age ${selection.ageYears}` : '';
  return `${branch} · ${stage}${milestone}${age}`;
};

export const nodeConversationKey = (selection: LifeSelection) => (
  selection.treeId && selection.branchId && selection.nodeId
    ? `life_node_conversation:${selection.treeId}:${selection.branchId}:${selection.nodeId}`
    : ''
);

export const buildGenerationPreview = (
  node: LifeNode,
  branch: LifeBranch | null,
  nodes: LifeNode[],
  action: LifeGenerationAction,
): LifeGenerationPreview => {
  const currentIndex = LIFE_STAGE_SEQUENCE.findIndex((stage) => stage.stageKey === node.stage_key);
  const nextStages = currentIndex >= 0 ? LIFE_STAGE_SEQUENCE.slice(currentIndex + 1) : [];
  const targetStages = action === 'next' ? nextStages.slice(0, 1) : nextStages;
  const futureNodeCount = nodes.filter(
    (item) => item.branch_id === node.branch_id && item.node_order > node.node_order,
  ).length;

  return {
    targetStages,
    futureNodeCount,
    requiresOverwriteConfirmation: futureNodeCount > 0,
    contextSources: [
      '当前节点阶段小传',
      '当前节点事件列表',
      '当前分支已发生的人生线',
      branch?.fork_reason ? '分支干预原因' : '主分支默认人生线',
      '当前节点知识与记忆范围',
    ],
    outputs: [
      action === 'next' ? '下一阶段小传' : '后续每个阶段小传',
      '可展开事件列表',
      '性格、关系、技能与身份线索变化',
      '后续知识掌握状态变化',
    ],
  };
};
