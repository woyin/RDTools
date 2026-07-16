import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import '../../test/mocks/api';
import WorkflowGraph from '../../components/WorkflowGraph';

describe('WorkflowGraph', () => {
  it('renders the empty-state message when graph has no nodes', () => {
    render(<WorkflowGraph graph={{ nodes: [], edges: [] }} />);
    expect(screen.getByText(/当前工作流为空/)).toBeTruthy();
  });

  it('renders nodes and edges as SVG for visualization', () => {
    const graph = {
      nodes: [
        { status: 'needs_triage', is_entry: true, is_terminal: false, incoming: [], outgoing: ['in_progress'] },
        { status: 'in_progress', is_entry: false, is_terminal: false, incoming: ['needs_triage'], outgoing: ['done'] },
        { status: 'done', is_entry: false, is_terminal: true, incoming: ['in_progress'], outgoing: [] },
      ],
      edges: [
        { from_status: 'needs_triage', to_status: 'in_progress', name: '开始', is_active: true },
        { from_status: 'in_progress', to_status: 'done', name: '完成', is_active: true },
      ],
    };
    const { container } = render(<WorkflowGraph graph={graph} />);
    // SVG node labels render the status text.
    expect(screen.getByText('needs_triage')).toBeTruthy();
    expect(screen.getByText('in_progress')).toBeTruthy();
    expect(screen.getByText('done')).toBeTruthy();
    // Edges rendered as <path> with arrowhead.
    const paths = container.querySelectorAll('path');
    expect(paths.length).toBeGreaterThanOrEqual(2); // 2 edges + 1 arrow marker
  });
});
