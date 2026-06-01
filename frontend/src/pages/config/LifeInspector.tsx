import React, { useEffect, useState } from 'react';
import { BookOpen, Brain, MessageCircle, Play, Plus, RefreshCw } from 'lucide-react';
import { ApiError, api, postJson } from '../../lib/api';
import { KnowledgeSearchResult, LifeBranch, LifeEvent, LifeNode, LifeNodeMemoryItem } from '../../types';
import { formatCapabilityBranchRole } from './capabilitySourceModel';
import { buildLifeNodeEvidenceQuery, buildLifeNodeEvidenceSummary } from './lifeNodeEvidence';

interface LifeInspectorProps {
  versionId: string;
  node: LifeNode | null;
  branch: LifeBranch | null;
  onChat: () => void;
  onSimulateNext: () => void;
  onSimulateToWork: () => void;
  onForkBeforeOverwrite: (node: LifeNode) => Promise<void>;
  onNodeUpdated?: (node: LifeNode) => void;
  onMessage?: (message: string) => void;
  actionBusy?: boolean;
}

export const LifeInspector: React.FC<LifeInspectorProps> = ({
  versionId,
  node,
  branch,
  onChat,
  onSimulateNext,
  onSimulateToWork,
  onForkBeforeOverwrite,
  onNodeUpdated,
  onMessage,
  actionBusy = false,
}) => {
  const [events, setEvents] = useState<LifeEvent[]>([]);
  const [expandedEventId, setExpandedEventId] = useState('');
  const [biography, setBiography] = useState('');
  const [eventTitle, setEventTitle] = useState('');
  const [eventDetail, setEventDetail] = useState('');
  const [pendingEdit, setPendingEdit] = useState<'' | 'biography' | 'event'>('');
  const [memoryItems, setMemoryItems] = useState<LifeNodeMemoryItem[]>([]);
  const [knowledgeChunks, setKnowledgeChunks] = useState<KnowledgeSearchResult['chunks']>([]);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setBiography(node?.stage_biography || '');
    setEventTitle('');
    setEventDetail('');
    setPendingEdit('');
    setExpandedEventId('');
    if (!node) {
      setEvents([]);
      setMemoryItems([]);
      setKnowledgeChunks([]);
      return;
    }
    onMessage?.('');
    api<{ events: LifeEvent[] }>(`/api/life/nodes/${encodeURIComponent(node.node_id)}/events`)
      .then((result) => setEvents(result.events))
      .catch(() => setEvents([]));
  }, [node?.node_id, onMessage]);

  useEffect(() => {
    let cancelled = false;
    if (!node || !branch || !versionId) {
      setMemoryItems([]);
      setKnowledgeChunks([]);
      setEvidenceLoading(false);
      return () => {
        cancelled = true;
      };
    }
    const query = buildLifeNodeEvidenceQuery(node, branch);
    setEvidenceLoading(true);
    Promise.all([
      api<{ memory_items: LifeNodeMemoryItem[] }>(
        `/api/life/nodes/${encodeURIComponent(node.node_id)}/memory-view?version_id=${encodeURIComponent(versionId)}&q=${encodeURIComponent(query)}&limit=6`,
      ).catch(() => ({ memory_items: [] })),
      postJson<KnowledgeSearchResult>('/api/knowledge/search', {
        version_id: versionId,
        tree_id: node.tree_id,
        branch_id: node.branch_id,
        node_id: node.node_id,
        query,
        top_k: 6,
      }).catch(() => ({
        retrieval_mode: 'unavailable',
        query,
        visible_pack_ids: [],
        pack_ids: [],
        chunk_ids: [],
        scores: {},
        chunks: [],
      })),
    ])
      .then(([memoryResult, knowledgeResult]) => {
        if (cancelled) return;
        setMemoryItems(memoryResult.memory_items);
        setKnowledgeChunks(knowledgeResult.chunks);
      })
      .finally(() => {
        if (!cancelled) setEvidenceLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [branch, node, versionId]);

  if (!node || !branch) {
    return (
      <div className="rounded-[8px] border border-dashed border-black/[0.12] bg-white p-5 text-[13px] text-gray-500">
        选择一个人生节点查看详情。
      </div>
    );
  }

  const isTrainingNode =
    branch.branch_role === 'main' &&
    branch.is_trainable === 1 &&
    node.stage_key === 'early_career' &&
    node.future_status === 'complete';
  const evidenceSummary = buildLifeNodeEvidenceSummary({
    memoryCount: memoryItems.length,
    knowledgeCount: knowledgeChunks.length,
    loading: evidenceLoading,
  });

  const confirmOverwrite = async () => {
    if (!pendingEdit) return;
    setBusy(true);
    try {
      if (pendingEdit === 'biography') {
        const updated = await api<LifeNode>(`/api/life/nodes/${encodeURIComponent(node.node_id)}`, {
          method: 'PATCH',
          body: JSON.stringify({ stage_biography: biography, confirm_destructive: true }),
        });
        onNodeUpdated?.(updated);
        onMessage?.('阶段小传已更新，后续未来已等待重新模拟');
      }
      if (pendingEdit === 'event') {
        const created = await api<LifeEvent>(`/api/life/nodes/${encodeURIComponent(node.node_id)}/events`, {
          method: 'POST',
          body: JSON.stringify({
            title: eventTitle.trim(),
            detail: eventDetail.trim(),
            event_type: 'life',
            confirm_destructive: true,
          }),
        });
        setEvents((prev) => [...prev, created]);
        setEventTitle('');
        setEventDetail('');
        onMessage?.('事件已添加，后续未来已等待重新模拟');
      }
      setPendingEdit('');
    } catch (error) {
      if (error instanceof ApiError && error.code === 'destructive_edit_confirmation_required') {
        setPendingEdit(pendingEdit);
      }
      onMessage?.(error instanceof Error ? error.message : '保存失败');
    } finally {
      setBusy(false);
    }
  };

  const requestEventAdd = () => {
    if (!eventTitle.trim()) {
      onMessage?.('请填写事件标题');
      return;
    }
    setPendingEdit('event');
  };

  const forkBeforeOverwrite = async () => {
    setBusy(true);
    try {
      await onForkBeforeOverwrite(node);
      onMessage?.('已 fork 保留当前未来，可以继续确认覆盖原节点');
    } catch (error) {
      onMessage?.(error instanceof Error ? error.message : 'fork 失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside className="min-h-0 overflow-y-auto rounded-[8px] border border-black/[0.08] bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[12px] font-semibold text-gray-500">{formatCapabilityBranchRole(branch.branch_role)}</div>
          <h3 className="mt-1 text-[16px] font-bold text-gray-950">{node.age_label} / {node.milestone_name}</h3>
          <p className="mt-1 text-[12px] text-gray-500">{node.stage_key} · age {node.age_years}</p>
        </div>
        {isTrainingNode && (
          <span className="rounded-[7px] bg-black px-2 py-1 text-[11px] font-semibold text-white">当前训练人设</span>
        )}
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onChat}
          className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white"
        >
          <MessageCircle size={15} /> 对话
        </button>
        <button
          type="button"
          onClick={onSimulateNext}
          disabled={busy || actionBusy}
          className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-black/[0.08] px-3 text-[13px] font-semibold text-gray-800 disabled:opacity-50"
        >
          <Play size={15} /> 生成下一阶段
        </button>
        <button
          type="button"
          onClick={onSimulateToWork}
          disabled={busy || actionBusy}
          className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-black/[0.08] px-3 text-[13px] font-semibold text-gray-800 disabled:opacity-50"
        >
          <RefreshCw size={15} /> 一键生成到工作
        </button>
      </div>

      <section className="mt-5 rounded-[8px] border border-black/[0.08] bg-[#FAFAFC] p-3">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="text-[13px] font-bold text-gray-950">节点证据范围</div>
            <p className="mt-1 text-[12px] leading-5 text-gray-500">{evidenceSummary}</p>
          </div>
          {evidenceLoading && <span className="text-[11px] font-semibold text-gray-400">读取中</span>}
        </div>
        <div className="mt-3 grid gap-2">
          <div className="rounded-[8px] bg-white p-2">
            <div className="flex items-center gap-1.5 text-[12px] font-bold text-gray-900">
              <Brain size={14} /> 可调用记忆
            </div>
            <div className="mt-2 space-y-1.5">
              {memoryItems.slice(0, 3).map((item) => (
                <div key={item.memory_id} className="text-[12px] leading-5 text-gray-600">
                  <span className="font-semibold text-gray-800">{item.topic || item.category}</span>
                  <span className="text-gray-400"> · </span>
                  {item.content}
                </div>
              ))}
              {!memoryItems.length && <div className="text-[12px] text-gray-400">暂无节点记忆</div>}
            </div>
          </div>
          <div className="rounded-[8px] bg-white p-2">
            <div className="flex items-center gap-1.5 text-[12px] font-bold text-gray-900">
              <BookOpen size={14} /> 命中知识
            </div>
            <div className="mt-2 space-y-1.5">
              {knowledgeChunks.slice(0, 3).map((chunk) => (
                <div key={chunk.chunk_id} className="text-[12px] leading-5 text-gray-600">
                  <span className="font-semibold text-gray-800">{chunk.pack_name || chunk.pack_key || '知识包'}</span>
                  <span className="text-gray-400"> · </span>
                  {chunk.content}
                </div>
              ))}
              {!knowledgeChunks.length && <div className="text-[12px] text-gray-400">暂无命中知识</div>}
            </div>
          </div>
        </div>
      </section>

      <section className="mt-5">
        <div className="text-[13px] font-bold text-gray-950">阶段小传</div>
        <textarea
          value={biography}
          onChange={(event) => setBiography(event.target.value)}
          className="mt-2 min-h-[120px] w-full resize-none rounded-[8px] border border-black/[0.08] px-3 py-2 text-[13px] leading-5 outline-none focus:border-black"
        />
        <button
          type="button"
          onClick={() => setPendingEdit('biography')}
          disabled={busy}
          className="mt-2 h-9 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
        >
          保存小传
        </button>
      </section>

      <section className="mt-5">
        <div className="text-[13px] font-bold text-gray-950">事件列表</div>
        <div className="mt-2 space-y-2">
          {events.map((event) => {
            const expanded = expandedEventId === event.event_id;
            return (
              <button
                key={event.event_id}
                type="button"
                onClick={() => setExpandedEventId(expanded ? '' : event.event_id)}
                className="w-full rounded-[8px] border border-black/[0.08] px-3 py-2 text-left text-[13px] hover:bg-black/[0.03]"
              >
                <div className="font-semibold text-gray-900">{event.title || event.event_type}</div>
                {expanded && <div className="mt-2 whitespace-pre-wrap text-[12px] leading-5 text-gray-600">{event.detail || event.summary}</div>}
              </button>
            );
          })}
          {!events.length && (
            <div className="rounded-[8px] border border-dashed border-black/[0.12] px-3 py-4 text-center text-[12px] text-gray-400">
              暂无事件
            </div>
          )}
        </div>
      </section>

      <section className="mt-5">
        <div className="text-[13px] font-bold text-gray-950">新增事件</div>
        <input
          value={eventTitle}
          onChange={(event) => setEventTitle(event.target.value)}
          placeholder="事件标题"
          className="mt-2 h-9 w-full rounded-[8px] border border-black/[0.08] px-3 text-[13px] outline-none focus:border-black"
        />
        <textarea
          value={eventDetail}
          onChange={(event) => setEventDetail(event.target.value)}
          placeholder="具体经历、原因和影响"
          className="mt-2 min-h-[84px] w-full resize-none rounded-[8px] border border-black/[0.08] px-3 py-2 text-[13px] leading-5 outline-none focus:border-black"
        />
        <button
          type="button"
          onClick={requestEventAdd}
          disabled={busy}
          className="mt-2 inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
        >
          <Plus size={15} /> 添加事件
        </button>
      </section>

      {pendingEdit && (
        <div className="mt-5 rounded-[8px] border border-amber-200 bg-amber-50 p-3">
          <div className="text-[13px] font-bold text-amber-900">确认覆盖当前节点</div>
          <p className="mt-2 text-[12px] leading-5 text-amber-800">
            保存后会覆盖当前节点内容，并清空本分支后续未来。若想保留当前未来，请先 fork 保留。
          </p>
          <div className="mt-3 grid gap-2">
            <button
              type="button"
              onClick={() => void forkBeforeOverwrite()}
              disabled={busy}
              className="h-9 rounded-[8px] border border-amber-300 bg-white px-3 text-[13px] font-semibold text-amber-900 disabled:opacity-50"
            >
              先 fork 保留当前未来
            </button>
            <button
              type="button"
              onClick={() => void confirmOverwrite()}
              disabled={busy}
              className="h-9 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
            >
              确认保存并清空未来
            </button>
            <button
              type="button"
              onClick={() => setPendingEdit('')}
              disabled={busy}
              className="h-9 rounded-[8px] px-3 text-[13px] font-semibold text-gray-700 hover:bg-black/[0.04] disabled:opacity-50"
            >
              取消
            </button>
          </div>
        </div>
      )}
    </aside>
  );
};
