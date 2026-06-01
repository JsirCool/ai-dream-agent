export type UiBranchRole = 'main' | 'dream_simulation' | 'directed_growth' | string;

export const normalizeUiBranchRole = (role?: string): UiBranchRole => {
  if (role === 'simulation') return 'dream_simulation';
  return role || '';
};

export const canApplyCapabilitySource = (branchRole?: string) => {
  const normalized = normalizeUiBranchRole(branchRole);
  return normalized === 'dream_simulation' || normalized === 'directed_growth';
};

export const formatCapabilityBranchRole = (role?: string) => {
  const normalized = normalizeUiBranchRole(role);
  if (normalized === 'main') return '主分支';
  if (normalized === 'directed_growth') return '定向成长分支';
  if (normalized === 'dream_simulation') return '梦境模拟分支';
  return '模拟分支';
};

export const formatCapabilityStatus = (status: string) => {
  const labels: Record<string, string> = {
    pending: '待探索',
    exploring: '探索中',
    ready: '待一键应用',
    partial: '部分应用',
    applied: '已应用',
    failed: '失败',
  };
  return labels[status] || status || '未知';
};

export const formatSourceKind = (kind: string) => {
  const labels: Record<string, string> = {
    material: '资料',
    wiki: '百科',
    paper: '论文',
    model: '模型',
    tool: '工具',
  };
  return labels[kind] || kind || '来源';
};

export const formatDownloadStatus = (status: string) => {
  const labels: Record<string, string> = {
    metadata_only: '仅元信息',
    full_text_downloaded: '已下载全文',
    download_failed: '下载失败',
  };
  return labels[status] || status || '未知';
};

export const buildCapabilityTriggerText = (payload: {
  ageLabel?: string;
  milestoneName?: string;
  stageBiography?: string;
  forkReason?: string;
}) => {
  return [
    payload.ageLabel,
    payload.milestoneName,
    payload.stageBiography,
    payload.forkReason,
  ]
    .filter(Boolean)
    .join(' / ');
};
