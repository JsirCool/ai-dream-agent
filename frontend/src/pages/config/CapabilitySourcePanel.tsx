import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, ExternalLink, Loader2, Search, X } from 'lucide-react';
import { api, postJson } from '../../lib/api';
import {
  CapabilityApplicationResult,
  CapabilityExplorationTask,
  CapabilitySourceCandidate,
} from '../../types';
import {
  canApplyCapabilitySource,
  formatCapabilityBranchRole,
  formatCapabilityStatus,
  formatDownloadStatus,
  formatSourceKind,
} from './capabilitySourceModel';

interface CapabilitySourcePanelProps {
  versionId: string;
  treeId: string;
  branchId: string;
  nodeId: string;
  branchRole: string;
  triggerText: string;
  initialTaskId?: string;
  onClose: () => void;
}

interface TaskPayload {
  task: CapabilityExplorationTask;
  candidates: CapabilitySourceCandidate[];
}

interface ApplyPayload {
  task: CapabilityExplorationTask;
  applied: CapabilityApplicationResult[];
  failed: { candidate_id: string; status: string; message?: string }[];
}

export const CapabilitySourcePanel: React.FC<CapabilitySourcePanelProps> = ({
  versionId,
  treeId,
  branchId,
  nodeId,
  branchRole,
  triggerText,
  initialTaskId = '',
  onClose,
}) => {
  const [task, setTask] = useState<CapabilityExplorationTask | null>(null);
  const [candidates, setCandidates] = useState<CapabilitySourceCandidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [message, setMessage] = useState('');
  const [report, setReport] = useState<ApplyPayload | null>(null);

  const canApply = canApplyCapabilitySource(branchRole);
  const availableCandidateIds = useMemo(
    () => candidates.filter((candidate) => candidate.apply_status !== 'applied').map((candidate) => candidate.candidate_id),
    [candidates],
  );

  const refreshTask = async (taskId: string) => {
    const result = await api<TaskPayload>(`/api/capability/explorations/${encodeURIComponent(taskId)}`);
    setTask(result.task);
    setCandidates(result.candidates);
    return result;
  };

  useEffect(() => {
    let cancelled = false;
    if (!versionId || !branchId || !nodeId) return () => {
      cancelled = true;
    };
    if (initialTaskId) {
      refreshTask(initialTaskId).catch(() => {
        if (!cancelled) setMessage('能力源任务读取失败');
      });
      return () => {
        cancelled = true;
      };
    }
    api<{ tasks: CapabilityExplorationTask[] }>(
      `/api/capability/explorations?version_id=${encodeURIComponent(versionId)}&branch_id=${encodeURIComponent(branchId)}&node_id=${encodeURIComponent(nodeId)}`,
    )
      .then(async (result) => {
        if (cancelled || !result.tasks.length) return;
        await refreshTask(result.tasks[0].task_id);
      })
      .catch(() => {
        if (!cancelled) setMessage('');
      });
    return () => {
      cancelled = true;
    };
  }, [branchId, initialTaskId, nodeId, versionId]);

  const startExploration = async () => {
    if (!canApply || !versionId || !treeId || !branchId) return;
    setLoading(true);
    setMessage('');
    setReport(null);
    try {
      const created = await postJson<TaskPayload>('/api/capability/explorations', {
        version_id: versionId,
        tree_id: treeId,
        branch_id: branchId,
        node_id: nodeId,
        trigger_source: 'growth_node',
        trigger_text: triggerText,
      });
      const explored = await postJson<TaskPayload>(
        `/api/capability/explorations/${encodeURIComponent(created.task.task_id)}/explore`,
        {},
      );
      setTask(explored.task);
      setCandidates(explored.candidates);
      setMessage('已生成候选能力源');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '探索失败');
    } finally {
      setLoading(false);
    }
  };

  const applyAll = async () => {
    if (!task || !availableCandidateIds.length) return;
    setApplying(true);
    setMessage('');
    try {
      const result = await postJson<ApplyPayload>(
        `/api/capability/explorations/${encodeURIComponent(task.task_id)}/apply`,
        { candidate_ids: availableCandidateIds, apply_mode: 'one_click' },
      );
      setReport(result);
      await refreshTask(task.task_id);
      setMessage(result.failed.length ? '部分候选应用失败' : '能力源已应用');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '应用失败');
    } finally {
      setApplying(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/30">
      <aside className="flex h-full w-full max-w-[420px] flex-col border-l border-black/[0.08] bg-white shadow-[0_20px_80px_rgba(15,23,42,0.24)]">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-black/[0.08] px-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-[13px] font-bold text-gray-950">
              <Search size={15} />
              <span>能力源</span>
              {task && (
                <span className="rounded-[7px] bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
                  {formatCapabilityStatus(task.status)}
                </span>
              )}
            </div>
            <div className="mt-0.5 text-[11px] font-semibold text-gray-500">
              {formatCapabilityBranchRole(branchRole)}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-[8px] text-gray-500 hover:bg-black/[0.05]"
            aria-label="关闭能力源"
          >
            <X size={16} />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {!canApply && (
            <div className="rounded-[8px] border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] leading-5 text-amber-800">
              主分支不能应用梦境或外部能力源。
            </div>
          )}

          <section className="rounded-[8px] border border-black/[0.08] bg-[#FAFAFC] p-3">
            <div className="text-[12px] font-bold text-gray-950">触发内容</div>
            <p className="mt-2 line-clamp-4 text-[12px] leading-5 text-gray-600">{triggerText || '未选择节点内容'}</p>
            <button
              type="button"
              onClick={() => void startExploration()}
              disabled={!canApply || loading || applying || !triggerText}
              className="mt-3 inline-flex h-9 w-full items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
            >
              {loading ? <Loader2 size={15} className="animate-spin" /> : <Search size={15} />}
              开始探索
            </button>
          </section>

          {message && <div className="mt-3 text-[12px] font-semibold text-gray-500">{message}</div>}

          {task && (
            <section className="mt-4 rounded-[8px] border border-black/[0.08] p-3">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-[12px] font-bold text-gray-950">{task.direction_label}</div>
                  <div className="mt-1 text-[11px] font-semibold text-gray-500">{task.direction_key}</div>
                </div>
                <span className="rounded-[7px] bg-gray-100 px-2 py-1 text-[11px] font-semibold text-gray-600">
                  {formatCapabilityStatus(task.status)}
                </span>
              </div>
            </section>
          )}

          <div className="mt-4 space-y-2">
            {candidates.map((candidate) => (
              <article key={candidate.candidate_id} className="rounded-[8px] border border-black/[0.08] p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="truncate text-[13px] font-bold text-gray-950">{candidate.title}</div>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      <span className="rounded-[6px] bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
                        {candidate.platform}
                      </span>
                      <span className="rounded-[6px] bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
                        {formatSourceKind(candidate.source_kind)}
                      </span>
                      <span className="rounded-[6px] bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
                        {formatDownloadStatus(candidate.download_status)}
                      </span>
                    </div>
                  </div>
                  {candidate.source_url && (
                    <a
                      href={candidate.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] text-gray-500 hover:bg-black/[0.05]"
                      aria-label="打开来源"
                    >
                      <ExternalLink size={15} />
                    </a>
                  )}
                </div>
                <p className="mt-2 line-clamp-3 text-[12px] leading-5 text-gray-600">{candidate.summary}</p>
                {candidate.apply_status === 'applied' && (
                  <div className="mt-2 inline-flex items-center gap-1.5 rounded-[7px] bg-emerald-50 px-2 py-1 text-[11px] font-bold text-emerald-700">
                    <CheckCircle2 size={13} />
                    已应用
                  </div>
                )}
              </article>
            ))}
            {task && !candidates.length && (
              <div className="rounded-[8px] border border-dashed border-black/[0.12] px-3 py-6 text-center text-[12px] text-gray-400">
                暂无候选
              </div>
            )}
          </div>

          {report && (
            <section className="mt-4 rounded-[8px] border border-emerald-100 bg-emerald-50 p-3">
              <div className="text-[12px] font-bold text-emerald-900">应用报告</div>
              <div className="mt-2 text-[12px] leading-5 text-emerald-800">
                成功 {report.applied.length} 项，失败 {report.failed.length} 项。
              </div>
            </section>
          )}
        </div>

        <footer className="shrink-0 border-t border-black/[0.08] p-4">
          <button
            type="button"
            onClick={() => void applyAll()}
            disabled={!canApply || !task || applying || loading || !availableCandidateIds.length}
            className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
          >
            {applying ? <Loader2 size={15} className="animate-spin" /> : <CheckCircle2 size={15} />}
            一键应用
          </button>
        </footer>
      </aside>
    </div>
  );
};
