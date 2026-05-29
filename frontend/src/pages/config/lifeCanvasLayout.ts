import { LifeBranch, LifeNode } from '../../types';

export interface CanvasNodeLayout {
  id: string;
  branchId: string;
  x: number;
  y: number;
  width: number;
  height: number;
  isMainBranch: boolean;
  isIntervention: boolean;
  isCurrentTrainingNode: boolean;
  node: LifeNode;
}

export interface CanvasWireLayout {
  id: string;
  fromNodeId: string;
  toNodeId: string;
  kind: 'stage' | 'fork';
}

export type ConnectionSide = 'top' | 'right' | 'bottom' | 'left';

export interface ConnectionPoint {
  x: number;
  y: number;
}

export interface LifeCanvasLayout {
  nodes: CanvasNodeLayout[];
  wires: CanvasWireLayout[];
}

const NODE_WIDTH = 300;
const NODE_HEIGHT = 76;
const COLUMN_GAP = 430;
const ROW_GAP = 150;
const ORIGIN_X = 80;
const ORIGIN_Y = 60;
const STRAIGHT_LINE_THRESHOLD = 8;

export const getConnectionPoint = (node: CanvasNodeLayout, side: ConnectionSide): ConnectionPoint => {
  if (side === 'top') return { x: node.x + node.width / 2, y: node.y };
  if (side === 'right') return { x: node.x + node.width, y: node.y + node.height / 2 };
  if (side === 'bottom') return { x: node.x + node.width / 2, y: node.y + node.height };
  return { x: node.x, y: node.y + node.height / 2 };
};

export const resolveConnectionSides = (
  from: CanvasNodeLayout,
  to: CanvasNodeLayout,
): { fromSide: ConnectionSide; toSide: ConnectionSide } => {
  const fromCenterX = from.x + from.width / 2;
  const fromCenterY = from.y + from.height / 2;
  const toCenterX = to.x + to.width / 2;
  const toCenterY = to.y + to.height / 2;
  const deltaX = toCenterX - fromCenterX;
  const deltaY = toCenterY - fromCenterY;

  if (Math.abs(deltaX) > Math.abs(deltaY)) {
    return deltaX >= 0 ? { fromSide: 'right', toSide: 'left' } : { fromSide: 'left', toSide: 'right' };
  }
  return deltaY >= 0 ? { fromSide: 'bottom', toSide: 'top' } : { fromSide: 'top', toSide: 'bottom' };
};

export const buildOrthogonalWirePath = (from: CanvasNodeLayout, to: CanvasNodeLayout): string => {
  const { fromSide, toSide } = resolveConnectionSides(from, to);
  const start = getConnectionPoint(from, fromSide);
  const end = getConnectionPoint(to, toSide);
  const leavesHorizontally = fromSide === 'left' || fromSide === 'right';

  if (leavesHorizontally) {
    if (Math.abs(start.y - end.y) <= STRAIGHT_LINE_THRESHOLD) {
      const y = Math.round((start.y + end.y) / 2);
      return `M ${start.x} ${y} L ${end.x} ${y}`;
    }
    const midX = Math.round((start.x + end.x) / 2);
    return `M ${start.x} ${start.y} L ${midX} ${start.y} L ${midX} ${end.y} L ${end.x} ${end.y}`;
  }

  if (Math.abs(start.x - end.x) <= STRAIGHT_LINE_THRESHOLD) {
    const x = Math.round((start.x + end.x) / 2);
    return `M ${x} ${start.y} L ${x} ${end.y}`;
  }
  const midY = Math.round((start.y + end.y) / 2);
  return `M ${start.x} ${start.y} L ${start.x} ${midY} L ${end.x} ${midY} L ${end.x} ${end.y}`;
};

export const buildLifeCanvasLayout = (branches: LifeBranch[], nodes: LifeNode[]): LifeCanvasLayout => {
  const branchOrder = [...branches].sort((a, b) => {
    if (a.branch_role === 'main' && b.branch_role !== 'main') return -1;
    if (b.branch_role === 'main' && a.branch_role !== 'main') return 1;
    if (a.branch_depth !== b.branch_depth) return a.branch_depth - b.branch_depth;
    return a.created_at.localeCompare(b.created_at);
  });
  const branchById = new Map(branchOrder.map((branch) => [branch.branch_id, branch]));
  const branchIndex = new Map(branchOrder.map((branch, index) => [branch.branch_id, index]));
  const sortedNodes = [...nodes].sort((a, b) => {
    if (a.branch_id !== b.branch_id) return (branchIndex.get(a.branch_id) || 0) - (branchIndex.get(b.branch_id) || 0);
    return a.node_order - b.node_order;
  });
  const mainNodeOrders = sortedNodes
    .filter((node) => branchById.get(node.branch_id)?.branch_role === 'main')
    .map((node) => node.node_order);
  const lastMainOrder = Math.max(...mainNodeOrders, -1);

  const layoutNodes = sortedNodes.map((node) => {
    const branch = branchById.get(node.branch_id);
    const column = branchIndex.get(node.branch_id) || 0;
    const isMainBranch = branch?.branch_role === 'main';
    const persistedX = typeof node.layout_json?.x === 'number' ? node.layout_json.x : null;
    const persistedY = typeof node.layout_json?.y === 'number' ? node.layout_json.y : null;

    return {
      id: node.node_id,
      branchId: node.branch_id,
      x: persistedX ?? ORIGIN_X + column * COLUMN_GAP,
      y: persistedY ?? ORIGIN_Y + node.node_order * ROW_GAP,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
      isMainBranch,
      isIntervention: node.node_type === 'intervention',
      isCurrentTrainingNode:
        isMainBranch &&
        node.stage_key === 'early_career' &&
        node.future_status === 'complete' &&
        node.node_order === lastMainOrder,
      node,
    };
  });

  const wires: CanvasWireLayout[] = [];
  for (const branch of branchOrder) {
    const branchNodes = layoutNodes
      .filter((node) => node.branchId === branch.branch_id)
      .sort((a, b) => a.node.node_order - b.node.node_order);
    for (let index = 1; index < branchNodes.length; index += 1) {
      wires.push({
        id: `${branchNodes[index - 1].id}:${branchNodes[index].id}`,
        fromNodeId: branchNodes[index - 1].id,
        toNodeId: branchNodes[index].id,
        kind: 'stage',
      });
    }
    if (branch.fork_node_id && branchNodes[0]) {
      wires.push({
        id: `${branch.fork_node_id}:${branchNodes[0].id}`,
        fromNodeId: branch.fork_node_id,
        toNodeId: branchNodes[0].id,
        kind: 'fork',
      });
    }
  }

  return { nodes: layoutNodes, wires };
};
