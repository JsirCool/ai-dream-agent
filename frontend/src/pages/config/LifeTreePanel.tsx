import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, GitBranch, Plus, Search, Split, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, postJson } from '../../lib/api';
import { useAppContext } from '../../store/AppContext';
import { LifeBranch, LifeNode, LifeTree } from '../../types';
import { LifeCanvas } from './LifeCanvas';
import { CapabilitySourcePanel } from './CapabilitySourcePanel';
import { LifeInspector } from './LifeInspector';
import {
  buildCapabilityTriggerText,
  CapabilitySourceHandoff,
  consumeCapabilitySourceHandoff,
} from './capabilitySourceModel';
import {
  buildGenerationOutcome,
  buildGenerationPreview,
  buildLifeSelection,
  LifeGenerationAction,
  LifeGenerationOutcome,
} from './lifeNodeActions';
import { resolveV13VersionId } from './v13';

export const LifeTreePanel: React.FC = () => {
  const navigate = useNavigate();
  const { lifeSelection, setLifeSelection } = useAppContext();
  const [versionId, setVersionId] = useState('');
  const [trees, setTrees] = useState<LifeTree[]>([]);
  const [branches, setBranches] = useState<LifeBranch[]>([]);
  const [nodes, setNodes] = useState<LifeNode[]>([]);
  const [selectedTreeId, setSelectedTreeId] = useState('');
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);
  const [interventionPrompt, setInterventionPrompt] = useState('中学开始系统学习音乐');
  const [generationAction, setGenerationAction] = useState<LifeGenerationAction | ''>('');
  const [generationNote, setGenerationNote] = useState('');
  const [generationOutcome, setGenerationOutcome] = useState<LifeGenerationOutcome | null>(null);
  const [capabilityPanelOpen, setCapabilityPanelOpen] = useState(false);
  const [capabilityInitialTaskId, setCapabilityInitialTaskId] = useState('');
  const capabilityHandoffRef = useRef<CapabilitySourceHandoff | null>(
    typeof window === 'undefined' ? null : consumeCapabilitySourceHandoff(window.localStorage),
  );

  const selectedNode = useMemo(
    () => nodes.find((node) => node.node_id === lifeSelection.nodeId) || null,
    [lifeSelection.nodeId, nodes],
  );
  const selectedBranch = useMemo(
    () => branches.find((branch) => branch.branch_id === selectedNode?.branch_id) || null,
    [branches, selectedNode?.branch_id],
  );
  const capabilityTriggerText = useMemo(
    () => buildCapabilityTriggerText({
      ageLabel: selectedNode?.age_label,
      milestoneName: selectedNode?.milestone_name,
      stageBiography: selectedNode?.stage_biography,
      forkReason: selectedBranch?.fork_reason,
    }),
    [selectedBranch?.fork_reason, selectedNode?.age_label, selectedNode?.milestone_name, selectedNode?.stage_biography],
  );
  const generationPreview = useMemo(
    () => (selectedNode && generationAction
      ? buildGenerationPreview(selectedNode, selectedBranch, nodes, generationAction)
      : null),
    [generationAction, nodes, selectedBranch, selectedNode],
  );

  const selectNode = (node: LifeNode, branchList = branches) => {
    const branch = branchList.find((item) => item.branch_id === node.branch_id) || null;
    setLifeSelection(buildLifeSelection(node, branch));
  };

  const updateNodeInState = (updated: LifeNode) => {
    setNodes((prev) => prev.map((node) => (node.node_id === updated.node_id ? updated : node)));
  };

  const loadTreeDetail = async (treeId: string, preferredBranchId = '', preferredNodeId = '') => {
    const branchResult = await api<{ branches: LifeBranch[] }>(`/api/life/trees/${encodeURIComponent(treeId)}/branches`);
    const nextBranches = branchResult.branches;
    const nodeGroups = await Promise.all(
      nextBranches.map((branch) =>
        api<{ nodes: LifeNode[] }>(`/api/life/branches/${encodeURIComponent(branch.branch_id)}/nodes`)
          .then((result) => result.nodes),
      ),
    );
    const nextNodes = nodeGroups.flat();
    setSelectedTreeId(treeId);
    setBranches(nextBranches);
    setNodes(nextNodes);

    const handoff = capabilityHandoffRef.current;
    const nextNode =
      (handoff?.treeId === treeId ? nextNodes.find((node) => node.node_id === handoff.nodeId) : null) ||
      nextNodes.find((node) => node.node_id === preferredNodeId) ||
      nextNodes.find((node) => node.node_id === lifeSelection.nodeId) ||
      nextNodes.find((node) => node.branch_id === preferredBranchId) ||
      nextNodes[0];
    if (nextNode) {
      selectNode(nextNode, nextBranches);
      if (handoff?.treeId === treeId && nextNode.node_id === handoff.nodeId && handoff.openPanel) {
        setCapabilityInitialTaskId(handoff.taskId);
        setCapabilityPanelOpen(true);
        setMessage('已打开梦境能力源候选');
        capabilityHandoffRef.current = null;
      }
    } else {
      setLifeSelection({ treeId, branchId: '', nodeId: '' });
    }
  };

  const loadTrees = async (nextVersionId = versionId) => {
    if (!nextVersionId) return;
    const result = await api<{ trees: LifeTree[] }>(`/api/life/trees?version_id=${encodeURIComponent(nextVersionId)}`);
    setTrees(result.trees);
    const handoff = capabilityHandoffRef.current;
    const nextTree =
      (handoff ? result.trees.find((tree) => tree.tree_id === handoff.treeId) : null) ||
      result.trees.find((tree) => tree.tree_id === lifeSelection.treeId) ||
      result.trees.find((tree) => tree.tree_id === selectedTreeId) ||
      result.trees[0];
    if (nextTree) {
      await loadTreeDetail(nextTree.tree_id);
    } else {
      setSelectedTreeId('');
      setBranches([]);
      setNodes([]);
      setLifeSelection({ treeId: '', branchId: '', nodeId: '' });
    }
  };

  const createTree = async () => {
    if (!versionId) return;
    setLoading(true);
    setMessage('');
    setGenerationOutcome(null);
    try {
      const tree = await postJson<LifeTree>('/api/life/trees', {
        version_id: versionId,
        life_seed: { source: 'config_page' },
      });
      setMessage('已创建人生树');
      await loadTrees(versionId);
      await loadTreeDetail(tree.tree_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '创建失败');
    } finally {
      setLoading(false);
    }
  };

  const forkSelectedNode = async () => {
    if (!lifeSelection.nodeId || !interventionPrompt.trim()) return;
    setLoading(true);
    setMessage('');
    setGenerationOutcome(null);
    try {
      const result = await postJson<{ branch: LifeBranch; first_node_id: string }>(
        `/api/life/nodes/${encodeURIComponent(lifeSelection.nodeId)}/interventions`,
        {
          intervention_type: 'manual',
          prompt: interventionPrompt.trim(),
        },
      );
      setMessage('已创建干预分支');
      await loadTreeDetail(result.branch.tree_id, result.branch.branch_id, result.first_node_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '干预失败');
    } finally {
      setLoading(false);
    }
  };

  const openGeneration = (action: LifeGenerationAction) => {
    setGenerationAction(action);
    setGenerationNote('');
    setMessage('');
    setGenerationOutcome(null);
  };

  const closeGeneration = () => {
    if (loading) return;
    setGenerationAction('');
    setGenerationNote('');
  };

  const simulateNext = async () => {
    if (!selectedNode) return;
    setLoading(true);
    setMessage('');
    try {
      const created = await postJson<LifeNode>(`/api/life/nodes/${encodeURIComponent(selectedNode.node_id)}/simulate-next`, {
        confirm_destructive: true,
        generation_note: generationNote.trim(),
      });
      const outcome = buildGenerationOutcome('next', [created], created.node_id);
      setGenerationOutcome(outcome);
      setMessage(outcome.title);
      setGenerationAction('');
      setGenerationNote('');
      await loadTreeDetail(created.tree_id, created.branch_id, created.node_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '生成失败');
    } finally {
      setLoading(false);
    }
  };

  const simulateToWork = async () => {
    if (!selectedNode) return;
    setLoading(true);
    setMessage('');
    try {
      const result = await postJson<{ branch_id: string; last_node_id?: string; nodes?: LifeNode[] }>(
        `/api/life/nodes/${encodeURIComponent(selectedNode.node_id)}/simulate-to-work`,
        {
          confirm_destructive: true,
          generation_note: generationNote.trim(),
        },
      );
      const createdNodes = Array.isArray(result.nodes) ? result.nodes : [];
      const outcome = buildGenerationOutcome('to_work', createdNodes, result.last_node_id || '');
      setGenerationOutcome(outcome);
      setMessage(outcome.title);
      setGenerationAction('');
      setGenerationNote('');
      await loadTreeDetail(selectedNode.tree_id, result.branch_id, result.last_node_id || selectedNode.node_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '生成失败');
    } finally {
      setLoading(false);
    }
  };

  const forkBeforeOverwrite = async (node: LifeNode) => {
    const result = await postJson<{ branch: LifeBranch; first_node_id: string }>(
      `/api/life/nodes/${encodeURIComponent(node.node_id)}/interventions`,
      {
        intervention_type: 'preserve_future_before_edit',
        prompt: `保留编辑前未来：${node.milestone_name}`,
      },
    );
    await loadTreeDetail(node.tree_id, result.branch.branch_id, node.node_id);
  };

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    resolveV13VersionId()
      .then(async (resolved) => {
        if (cancelled) return;
        const handoffVersionId = capabilityHandoffRef.current?.versionId;
        const nextVersionId = handoffVersionId || resolved;
        setVersionId(nextVersionId);
        await loadTrees(nextVersionId);
      })
      .catch((error) => setMessage(error instanceof Error ? error.message : '加载失败'))
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="h-full min-h-0 grid grid-cols-1 gap-4 xl:grid-cols-[280px_minmax(0,1fr)_360px]">
      <div className="min-h-0 overflow-y-auto rounded-[8px] border border-black/[0.08] bg-white p-4">
        <button
          type="button"
          onClick={createTree}
          disabled={loading || !versionId}
          className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
        >
          <Plus size={16} /> 新建人生树
        </button>

        <div className="mt-4 space-y-2">
          {trees.map((tree) => (
            <button
              key={tree.tree_id}
              type="button"
              onClick={() => loadTreeDetail(tree.tree_id).catch((error) => setMessage(error instanceof Error ? error.message : '加载失败'))}
              className={`w-full rounded-[8px] border px-3 py-2 text-left text-[13px] transition ${
                selectedTreeId === tree.tree_id
                  ? 'border-black bg-black text-white'
                  : 'border-black/[0.08] bg-[#FAFAFC] text-gray-700 hover:bg-black/[0.04]'
              }`}
            >
              <div className="font-semibold">人生树</div>
            </button>
          ))}
          {!trees.length && (
            <div className="rounded-[8px] border border-dashed border-black/[0.12] px-3 py-6 text-center text-[12px] text-gray-400">
              暂无人生树
            </div>
          )}
        </div>

        <div className="mt-5 rounded-[8px] border border-black/[0.08] bg-[#FAFAFC] p-3">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-black">
            <Split size={16} /> 从当前节点创建干预
          </div>
          <textarea
            value={interventionPrompt}
            onChange={(event) => setInterventionPrompt(event.target.value)}
            className="mt-2 min-h-[86px] w-full resize-none rounded-[8px] border border-black/[0.08] bg-white px-3 py-2 text-[13px] outline-none focus:border-black"
          />
          <button
            type="button"
            onClick={forkSelectedNode}
            disabled={!lifeSelection.nodeId || loading}
            className="mt-2 inline-flex h-9 w-full items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
          >
            <Split size={15} /> 创建分支
          </button>
        </div>
      </div>

      <main className="flex h-full min-h-0 flex-col">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-black">
            <GitBranch size={16} /> 人生画布
          </div>
          <div className="flex items-center gap-2">
            {message && <p className="text-[12px] font-medium text-gray-500">{message}</p>}
            <button
              type="button"
              onClick={() => {
                setCapabilityInitialTaskId('');
                setCapabilityPanelOpen(true);
              }}
              disabled={!selectedNode || !selectedBranch}
              className="inline-flex h-8 items-center gap-2 rounded-[8px] border border-black/[0.08] bg-white px-3 text-[12px] font-semibold text-gray-700 hover:bg-black/[0.04] disabled:opacity-50"
            >
              <Search size={14} /> 能力源
            </button>
          </div>
        </div>
        {generationOutcome && (
          <div className="mb-3 rounded-[8px] border border-emerald-100 bg-emerald-50 px-3 py-2">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-[13px] font-bold text-emerald-900">
                  <CheckCircle2 size={15} />
                  <span>{generationOutcome.title}</span>
                  <span className="text-[12px] font-semibold text-emerald-700">{generationOutcome.countLabel}</span>
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {generationOutcome.stageLabels.map((label) => (
                    <span key={label} className="rounded-[7px] bg-white px-2 py-1 text-[11px] font-semibold text-emerald-800">
                      {label}
                    </span>
                  ))}
                </div>
                <p className="mt-2 text-[12px] leading-5 text-emerald-800">
                  {generationOutcome.selectedNodeLabel}。{generationOutcome.nextStepHint}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setGenerationOutcome(null)}
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[7px] text-emerald-700 hover:bg-emerald-100"
                aria-label="关闭生成结果"
              >
                <X size={14} />
              </button>
            </div>
          </div>
        )}
        <div className="min-h-0 flex-1">
          <LifeCanvas
            branches={branches}
            nodes={nodes}
            selectedNodeId={lifeSelection.nodeId}
            onSelectNode={selectNode}
            onNodeLayoutSaved={updateNodeInState}
            onMessage={setMessage}
          />
        </div>
      </main>

      <LifeInspector
        versionId={versionId}
        node={selectedNode}
        branch={selectedBranch}
        onChat={() => {
          if (selectedNode) {
            selectNode(selectedNode);
          }
          navigate('/chat');
        }}
        onSimulateNext={() => openGeneration('next')}
        onSimulateToWork={() => openGeneration('to_work')}
        onForkBeforeOverwrite={forkBeforeOverwrite}
        onNodeUpdated={(node) => {
          updateNodeInState(node);
          void loadTreeDetail(node.tree_id, node.branch_id, node.node_id);
        }}
        onMessage={setMessage}
        actionBusy={loading}
      />

      {capabilityPanelOpen && selectedNode && selectedBranch && (
        <CapabilitySourcePanel
          versionId={versionId}
          treeId={selectedNode.tree_id}
          branchId={selectedNode.branch_id}
          nodeId={selectedNode.node_id}
          branchRole={selectedBranch.branch_role}
          triggerText={capabilityTriggerText}
          initialTaskId={capabilityInitialTaskId}
          onClose={() => setCapabilityPanelOpen(false)}
        />
      )}

      {generationPreview && selectedNode && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 px-4">
          <div className="w-full max-w-[640px] rounded-[8px] border border-black/[0.08] bg-white p-5 shadow-[0_24px_80px_rgba(15,23,42,0.22)]">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[12px] font-semibold text-gray-500">
                  {generationAction === 'next' ? '生成下一阶段' : '一键生成到工作'}
                </div>
                <h3 className="mt-1 text-[18px] font-bold text-gray-950">
                  {selectedNode.age_label} / {selectedNode.milestone_name}
                </h3>
                <p className="mt-1 text-[12px] text-gray-500">
                  AI 会只读取当前分支已经发生的经历、事件、干预原因、节点知识和记忆范围，推演后续人生；不会读取目标阶段之后的未来节点。
                </p>
              </div>
              <button
                type="button"
                onClick={closeGeneration}
                disabled={loading}
                className="h-8 rounded-[8px] px-3 text-[13px] font-semibold text-gray-500 hover:bg-black/[0.04] disabled:opacity-50"
              >
                取消
              </button>
            </div>

            {generationPreview.requiresOverwriteConfirmation && (
              <div className="mt-4 rounded-[8px] border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] leading-5 text-amber-800">
                当前节点后面已有 {generationPreview.futureNodeCount} 个未来节点。确认生成后，会清空这些后续节点并重新模拟；如果想保留当前版本，请先 fork 分支。
              </div>
            )}

            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <section className="rounded-[8px] border border-black/[0.08] p-3">
                <div className="text-[12px] font-bold text-gray-950">将生成</div>
                <div className="mt-2 space-y-1">
                  {generationPreview.targetStages.map((stage) => (
                    <div key={stage.stageKey} className="rounded-[7px] bg-[#F6F7FA] px-2 py-1.5 text-[12px] text-gray-700">
                      {stage.ageLabel} / {stage.milestoneName} · age {stage.ageYears}
                    </div>
                  ))}
                  {!generationPreview.targetStages.length && (
                    <div className="rounded-[7px] border border-dashed border-black/[0.12] px-2 py-3 text-center text-[12px] text-gray-400">
                      当前已经到最后阶段
                    </div>
                  )}
                </div>
              </section>
              <section className="rounded-[8px] border border-black/[0.08] p-3">
                <div className="text-[12px] font-bold text-gray-950">上下文来源</div>
                <div className="mt-2 space-y-1">
                  {generationPreview.contextSources.map((source) => (
                    <div key={source} className="text-[12px] leading-5 text-gray-600">· {source}</div>
                  ))}
                </div>
              </section>
            </div>

            <section className="mt-3 rounded-[8px] border border-black/[0.08] p-3">
              <div className="text-[12px] font-bold text-gray-950">AI 输出</div>
              <div className="mt-2 grid gap-1 sm:grid-cols-2">
                {generationPreview.outputs.map((output) => (
                  <div key={output} className="text-[12px] leading-5 text-gray-600">· {output}</div>
                ))}
              </div>
            </section>

            <label className="mt-4 block">
              <span className="text-[12px] font-bold text-gray-950">本次生成补充说明（可选）</span>
              <textarea
                value={generationNote}
                onChange={(event) => setGenerationNote(event.target.value)}
                placeholder="例如：继续接触音乐，但不要直接成为职业音乐人"
                className="mt-2 min-h-[86px] w-full resize-none rounded-[8px] border border-black/[0.08] px-3 py-2 text-[13px] outline-none focus:border-black"
              />
            </label>

            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={closeGeneration}
                disabled={loading}
                className="h-9 rounded-[8px] px-4 text-[13px] font-semibold text-gray-600 hover:bg-black/[0.04] disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void (generationAction === 'next' ? simulateNext() : simulateToWork())}
                disabled={loading || !generationPreview.targetStages.length}
                className="h-9 rounded-[8px] bg-black px-4 text-[13px] font-semibold text-white disabled:opacity-50"
              >
                {loading ? '生成中' : '确认生成'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
