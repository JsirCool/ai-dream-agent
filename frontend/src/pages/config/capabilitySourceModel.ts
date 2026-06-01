export type UiBranchRole = 'main' | 'dream_simulation' | 'directed_growth' | string;

interface HandoffStorage {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => unknown;
  removeItem: (key: string) => unknown;
}

export interface CapabilitySourceHandoff {
  versionId: string;
  taskId: string;
  treeId: string;
  branchId: string;
  nodeId: string;
  branchRole: string;
  triggerText: string;
  openPanel: boolean;
}

export const CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY = 'app_capability_source_handoff';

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

export const normalizeCapabilitySourceHandoff = (value: unknown): CapabilitySourceHandoff | null => {
  if (!value || typeof value !== 'object') return null;
  const payload = value as Record<string, unknown>;
  const handoff: CapabilitySourceHandoff = {
    versionId: String(payload.versionId || ''),
    taskId: String(payload.taskId || ''),
    treeId: String(payload.treeId || ''),
    branchId: String(payload.branchId || ''),
    nodeId: String(payload.nodeId || ''),
    branchRole: normalizeUiBranchRole(String(payload.branchRole || '')),
    triggerText: String(payload.triggerText || ''),
    openPanel: payload.openPanel !== false,
  };
  if (!handoff.versionId || !handoff.taskId || !handoff.treeId || !handoff.branchId || !handoff.nodeId) return null;
  if (!canApplyCapabilitySource(handoff.branchRole)) return null;
  return handoff;
};

export const writeCapabilitySourceHandoff = (
  storage: HandoffStorage,
  handoff: Omit<CapabilitySourceHandoff, 'openPanel'> & { openPanel?: boolean },
) => {
  storage.setItem(
    CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY,
    JSON.stringify({ ...handoff, openPanel: handoff.openPanel !== false }),
  );
};

export const consumeCapabilitySourceHandoff = (storage: HandoffStorage): CapabilitySourceHandoff | null => {
  try {
    const raw = storage.getItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    storage.removeItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    return raw ? normalizeCapabilitySourceHandoff(JSON.parse(raw)) : null;
  } catch {
    storage.removeItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    return null;
  }
};
