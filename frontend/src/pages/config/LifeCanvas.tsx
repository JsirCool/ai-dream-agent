import React, { useEffect, useMemo, useRef, useState } from 'react';
import { LocateFixed, Maximize2, Minimize2, Move } from 'lucide-react';
import { postJson } from '../../lib/api';
import { LifeBranch, LifeNode } from '../../types';
import { buildLifeCanvasLayout, buildOrthogonalWirePath, CanvasNodeLayout } from './lifeCanvasLayout';

interface LifeCanvasProps {
  branches: LifeBranch[];
  nodes: LifeNode[];
  selectedNodeId: string;
  onSelectNode: (node: LifeNode) => void;
  onNodeLayoutSaved?: (node: LifeNode) => void;
  onMessage?: (message: string) => void;
}

type DragState =
  | { type: 'pan'; startX: number; startY: number; startPanX: number; startPanY: number }
  | { type: 'node'; node: CanvasNodeLayout; startX: number; startY: number; originX: number; originY: number };

export const LifeCanvas: React.FC<LifeCanvasProps> = ({
  branches,
  nodes,
  selectedNodeId,
  onSelectNode,
  onNodeLayoutSaved,
  onMessage,
}) => {
  const [pan, setPan] = useState({ x: 24, y: 24 });
  const [zoom, setZoom] = useState(1);
  const [isExpanded, setIsExpanded] = useState(false);
  const [draftPositions, setDraftPositions] = useState<Record<string, { x: number; y: number }>>({});
  const dragRef = useRef<DragState | null>(null);
  const movedRef = useRef(false);

  const layout = useMemo(() => buildLifeCanvasLayout(branches, nodes), [branches, nodes]);
  const nodeLayouts = layout.nodes.map((item) => {
    const draft = draftPositions[item.id];
    return draft ? { ...item, x: draft.x, y: draft.y } : item;
  });
  const nodeById = new Map<string, CanvasNodeLayout>(nodeLayouts.map((node) => [node.id, node] as const));

  useEffect(() => {
    setDraftPositions({});
  }, [nodes]);

  useEffect(() => {
    if (!isExpanded) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsExpanded(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isExpanded]);

  const persistNodePosition = async (node: CanvasNodeLayout, x: number, y: number) => {
    try {
      const updated = await postJson<LifeNode>(`/api/life/nodes/${encodeURIComponent(node.id)}/layout`, {
        layout: { x, y },
      });
      onNodeLayoutSaved?.(updated);
      onMessage?.('节点位置已保存');
    } catch (error) {
      onMessage?.(error instanceof Error ? error.message : '节点位置保存失败');
    }
  };

  const onCanvasMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (event.button !== 2 || target.closest('button')) return;
    event.preventDefault();
    dragRef.current = {
      type: 'pan',
      startX: event.clientX,
      startY: event.clientY,
      startPanX: pan.x,
      startPanY: pan.y,
    };
  };

  const onNodeMouseDown = (event: React.MouseEvent<HTMLButtonElement>, node: CanvasNodeLayout) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    movedRef.current = false;
    dragRef.current = {
      type: 'node',
      node,
      startX: event.clientX,
      startY: event.clientY,
      originX: node.x,
      originY: node.y,
    };
  };

  const onMouseMove = (event: React.MouseEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    if (drag.type === 'pan') {
      setPan({
        x: drag.startPanX + event.clientX - drag.startX,
        y: drag.startPanY + event.clientY - drag.startY,
      });
      return;
    }
    const nextX = drag.originX + (event.clientX - drag.startX) / zoom;
    const nextY = drag.originY + (event.clientY - drag.startY) / zoom;
    movedRef.current = Math.abs(event.clientX - drag.startX) + Math.abs(event.clientY - drag.startY) > 4;
    setDraftPositions((prev) => ({
      ...prev,
      [drag.node.id]: { x: Math.round(nextX), y: Math.round(nextY) },
    }));
  };

  const onMouseUp = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (!drag || drag.type !== 'node') return;
    const draft = draftPositions[drag.node.id];
    if (draft && movedRef.current) {
      void persistNodePosition(drag.node, draft.x, draft.y);
    } else {
      onSelectNode(drag.node.node);
    }
  };

  const onWheel = (event: React.WheelEvent<HTMLDivElement>) => {
    event.preventDefault();
    setZoom((current) => Math.min(1.8, Math.max(0.55, current + (event.deltaY > 0 ? -0.08 : 0.08))));
  };

  const resetView = () => {
    setPan({ x: 24, y: 24 });
    setZoom(1);
  };

  return (
    <div
      className={[
        'overflow-hidden bg-[#FBFBFC]',
        isExpanded
          ? 'fixed inset-0 z-50 h-screen rounded-none border-0'
          : 'h-full min-h-[560px] rounded-[8px] border border-black/[0.08]',
        isExpanded ? '' : 'relative',
      ].join(' ')}
      onContextMenu={(event) => event.preventDefault()}
      onMouseDown={onCanvasMouseDown}
      onMouseMove={onMouseMove}
      onMouseUp={onMouseUp}
      onMouseLeave={onMouseUp}
      onWheel={onWheel}
    >
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle,#D8DCE2_1px,transparent_1px)] [background-size:22px_22px]" />
      <div className="absolute right-3 top-3 z-20 flex items-center gap-2 rounded-[8px] border border-black/[0.06] bg-white px-2 py-1 text-[12px] text-gray-600 shadow-sm">
        <button
          onClick={() => setIsExpanded((current) => !current)}
          className="inline-flex h-8 w-8 items-center justify-center rounded-[7px] hover:bg-black/[0.04]"
          title={isExpanded ? '收起画布' : '放大画布'}
          aria-label={isExpanded ? '收起画布' : '放大画布'}
          type="button"
        >
          {isExpanded ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
        </button>
        <button
          onClick={resetView}
          className="inline-flex h-8 w-8 items-center justify-center rounded-[7px] hover:bg-black/[0.04]"
          title="重置视图"
          type="button"
        >
          <LocateFixed size={15} />
        </button>
        <span>{Math.round(zoom * 100)}%</span>
      </div>
      <div
        className="absolute left-0 top-0"
        style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: '0 0' }}
      >
        <svg className="absolute left-0 top-0 h-[1600px] w-[2400px] overflow-visible">
          {layout.wires.map((wire) => {
            const from = nodeById.get(wire.fromNodeId);
            const to = nodeById.get(wire.toNodeId);
            if (!from || !to) return null;
            return (
              <path
                key={wire.id}
                d={buildOrthogonalWirePath(from, to)}
                fill="none"
                stroke={wire.kind === 'fork' ? '#111827' : '#B9BEC8'}
                strokeDasharray={wire.kind === 'fork' ? '5 5' : undefined}
                strokeWidth={2}
              />
            );
          })}
        </svg>
        {nodeLayouts.map((item) => {
          const selected = item.id === selectedNodeId;
          const className = [
            'absolute flex flex-col justify-center rounded-[8px] border px-4 text-left shadow-sm transition',
            selected ? 'border-black bg-black text-white' : 'border-black/[0.14] bg-white text-gray-900 hover:border-black/40',
            item.isIntervention ? 'border-dashed' : '',
            item.isCurrentTrainingNode && !selected ? 'ring-2 ring-black' : '',
          ].join(' ');
          return (
            <button
              key={item.id}
              type="button"
              className={className}
              style={{ left: item.x, top: item.y, width: item.width, height: item.height }}
              onMouseDown={(event) => onNodeMouseDown(event, item)}
              onClick={() => {
                if (!movedRef.current) onSelectNode(item.node);
              }}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-[13px] font-semibold">{item.node.age_label} / {item.node.milestone_name}</span>
                <Move size={14} className="shrink-0 opacity-45" />
              </div>
              <div className="mt-1 truncate text-[12px] opacity-70">
                {item.isMainBranch ? '主分支' : '模拟分支'} · age {item.node.age_years}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
};
