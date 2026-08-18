import { useMemo } from 'react';

/**
 * WorkflowGraph — visualizes a workflow as a directed graph (SVG).
 *
 * Props:
 *   graph: { nodes: [{status, is_entry, is_terminal, color, position_x,
 *                     position_y, incoming, outgoing}], edges: [{from_status,
 *                     to_status, name, role_required, is_active}] }
 *
 * Layout: layers by longest path from entry nodes (or topological-ish via
 * BFS). Nodes that the backend pre-positioned (position_x/y) honor those
 * coordinates. No external graph library — pure SVG + math.
 */
const NODE_W = 150;
const NODE_H = 56;
const LAYER_GAP = 90;
const NODE_GAP = 40;
const PADDING = 40;

function markPrePositioned(byStatus) {
  const prePositioned = new Set();
  byStatus.forEach((n) => {
    if (n.position_x != null && n.position_y != null) {
      n.x = n.position_x;
      n.y = n.position_y;
      prePositioned.add(n.status);
    }
  });
  return prePositioned;
}

function bfsStep(frontier, byStatus, depth, visited) {
  const next = [];
  for (const s of frontier) {
    const node = byStatus.get(s);
    for (const t of node.outgoing || []) {
      const nextDepth = (depth.get(s) || 0) + 1;
      if (!visited.has(t)) {
        depth.set(t, nextDepth);
        visited.add(t);
        next.push(t);
      } else {
        depth.set(t, Math.max(depth.get(t) || 0, nextDepth));
      }
    }
  }
  return next;
}

function computeDepth(nodes, byStatus) {
  const depth = new Map(nodes.map((n) => [n.status, 0]));
  const incoming = new Map(nodes.map((n) => [n.status, n.incoming || []]));
  const entryStatuses = nodes.filter((n) => (n.is_entry || !(incoming.get(n.status) || []).length)).map((n) => n.status);
  const seed = entryStatuses.length ? entryStatuses : [nodes[0].status];
  const visited = new Set(seed);
  let frontier = [...seed];
  while (frontier.length) {
    frontier = bfsStep(frontier, byStatus, depth, visited);
  }
  let maxDepth = Math.max(0, ...depth.values());
  byStatus.forEach((n) => {
    if (!visited.has(n.status)) {
      maxDepth += 1;
      depth.set(n.status, maxDepth);
    }
  });
  return { depth, maxDepth };
}

function groupByLayer(byStatus, depth) {
  const layers = new Map();
  byStatus.forEach((n) => {
    const d = depth.get(n.status) || 0;
    if (!layers.has(d)) layers.set(d, []);
    layers.get(d).push(n.status);
  });
  return layers;
}

function computeBounds(byStatus, layers, prePositioned) {
  let maxX = 0;
  let maxY = 0;
  [...layers.keys()].sort((a, b) => a - b).forEach((d) => {
    const col = layers.get(d);
    col.forEach((s, i) => {
      const n = byStatus.get(s);
      if (!prePositioned.has(s)) {
        n.x = PADDING + d * (NODE_W + LAYER_GAP);
        n.y = PADDING + i * (NODE_H + NODE_GAP);
      }
      maxX = Math.max(maxX, n.x + NODE_W);
      maxY = Math.max(maxY, n.y + NODE_H);
    });
  });
  return { width: maxX + PADDING, height: maxY + PADDING };
}

function layout(graph) {
  const { nodes = [], edges = [] } = graph;
  if (!nodes.length) return { nodes: [], edges: [], width: 0, height: 0 };

  const byStatus = new Map(nodes.map((n) => [n.status, { ...n, x: null, y: null }]));
  const prePositioned = markPrePositioned(byStatus);
  const { depth } = computeDepth(nodes, byStatus);
  const layers = groupByLayer(byStatus, depth);
  const { width, height } = computeBounds(byStatus, layers, prePositioned);

  return { nodes: [...byStatus.values()], edges, width, height };
}

function edgePath(from, to) {
  const x1 = from.x + NODE_W;
  const y1 = from.y + NODE_H / 2;
  const x2 = to.x;
  const y2 = to.y + NODE_H / 2;
  const mx = (x1 + x2) / 2;
  return `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
}

export default function WorkflowGraph({ graph }) {
  const laid = useMemo(() => layout(graph || {}), [graph]);
  if (!graph || !graph.nodes?.length) {
    return (
      <div className="bg-white rounded-lg border border-gray-100 p-10 text-center text-sm text-gray-500">
        当前工作流为空，点击"使用模板"生成后即可可视化查看
      </div>
    );
  }
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm overflow-auto">
      <div className="p-4 border-b border-gray-100 flex items-center justify-between">
        <h2 className="font-semibold text-gray-800">工作流图</h2>
        <div className="flex items-center gap-3 text-xs text-gray-500">
          <span className="inline-flex items-center gap-1"><span className="w-3 h-3 rounded bg-emerald-100 border border-emerald-300" />入口</span>
          <span className="inline-flex items-center gap-1"><span className="w-3 h-3 rounded bg-gray-100 border border-gray-300" />状态</span>
          <span className="inline-flex items-center gap-1"><span className="w-3 h-3 rounded bg-indigo-100 border border-indigo-300" />终态</span>
        </div>
      </div>
      <svg width={laid.width} height={laid.height} className="block">
        <defs>
          <marker id="wf-arrow" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto" markerUnits="strokeWidth">
            <path d="M0,0 L9,3 L0,6 Z" fill="#94a3b8" />
          </marker>
        </defs>
        {laid.edges.map((e, i) => {
          const from = laid.nodes.find((n) => n.status === e.from_status);
          const to = laid.nodes.find((n) => n.status === e.to_status);
          if (!from || !to) return null;
          return (
            <g key={`edge-${i}`}>
              <path
                d={edgePath(from, to)}
                fill="none"
                stroke={e.is_active === false ? '#e2e8f0' : '#94a3b8'}
                strokeWidth={2}
                markerEnd="url(#wf-arrow)"
              />
              <title>{`${e.from_status} → ${e.to_status}: ${e.name}${e.role_required ? ` (${e.role_required})` : ''}`}</title>
            </g>
          );
        })}
        {laid.nodes.map((n) => {
          const fill = n.is_entry ? '#ecfdf5' : n.is_terminal ? '#eef2ff' : '#f9fafb';
          const stroke = n.is_entry ? '#34d399' : n.is_terminal ? '#6366f1' : '#d1d5db';
          return (
            <g key={`node-${n.status}`}>
              <rect
                x={n.x} y={n.y} width={NODE_W} height={NODE_H}
                rx={8} fill={n.color || fill} stroke={stroke} strokeWidth={1.5}
              />
              <text
                x={n.x + NODE_W / 2} y={n.y + NODE_H / 2 - 4}
                textAnchor="middle" className="fill-gray-800"
                style={{ fontSize: 13, fontWeight: 600 }}
              >{n.status}</text>
              <text
                x={n.x + NODE_W / 2} y={n.y + NODE_H / 2 + 12}
                textAnchor="middle" className="fill-gray-400"
                style={{ fontSize: 10 }}
              >{n.is_entry ? '入口' : n.is_terminal ? '终态' : '状态'}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
