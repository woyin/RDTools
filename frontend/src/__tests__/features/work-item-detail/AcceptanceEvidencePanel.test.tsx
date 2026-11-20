/** Z4-T3: acceptance evidence panel — conclusion tri-state, stale marks, kind form. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { workItemsApi, authApi } = vi.hoisted(() => ({
  workItemsApi: {
    acceptanceEvidence: vi.fn(),
    createAcceptanceEvidence: vi.fn(),
    deleteAcceptanceEvidence: vi.fn(),
  },
  authApi: { me: vi.fn() },
}));
vi.mock('../../../api/client', () => ({ workItemsApi, authApi }));

import AcceptanceEvidencePanel from '../../../features/work-item-detail/AcceptanceEvidencePanel';

function evidence(overrides: Record<string, unknown>) {
  return {
    id: 'ev-1',
    kind: 'commit',
    url: null,
    title: null,
    sha: 'abc1234',
    test_name: null,
    test_status: null,
    verdict: null,
    note: null,
    work_item_revision: 7,
    stale: false,
    created_by: 'u-me',
    created_at: '2026-11-17T00:00:00Z',
    ...overrides,
  };
}

function payload(overrides: Record<string, unknown> = {}) {
  return {
    work_item_revision: 7,
    items: [],
    summary: {
      conclusion: 'unknown',
      self_reported: true,
      current_count: 0,
      stale_count: 0,
      kinds_present: [],
      missing_kinds: ['pull_request', 'commit', 'test_result', 'human_conclusion'],
      conflicts: [],
    },
    ...overrides,
  };
}

describe('AcceptanceEvidencePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authApi.me.mockResolvedValue({ data: { id: 'u-me', role: 'member' } });
    workItemsApi.acceptanceEvidence.mockResolvedValue({ data: payload() });
  });

  it('renders unknown conclusion without evidence', async () => {
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);

    expect(await screen.findByTestId('evidence-conclusion')).toHaveTextContent('未知');
    expect(screen.getByTestId('evidence-empty')).toBeInTheDocument();
  });

  it('marks stale revision evidence', async () => {
    workItemsApi.acceptanceEvidence.mockResolvedValue({
      data: payload({
        items: [evidence({ id: 'ev-old', work_item_revision: 6, stale: true })],
        summary: {
          conclusion: 'unknown', self_reported: true, current_count: 0, stale_count: 1,
          kinds_present: [], missing_kinds: ['human_conclusion'], conflicts: [],
        },
      }),
    });
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);

    expect(await screen.findByTestId('evidence-stale-ev-old')).toHaveTextContent('旧版本');
  });

  it('never marks satisfied for pull request only', async () => {
    workItemsApi.acceptanceEvidence.mockResolvedValue({
      data: payload({
        items: [evidence({ id: 'ev-pr', kind: 'pull_request', sha: null, url: 'https://example.com/pr/1' })],
        summary: {
          conclusion: 'unknown', self_reported: true, current_count: 1, stale_count: 0,
          kinds_present: ['pull_request'], missing_kinds: ['commit', 'test_result', 'human_conclusion'], conflicts: [],
        },
      }),
    });
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);

    const conclusion = await screen.findByTestId('evidence-conclusion');
    expect(conclusion).toHaveTextContent('未知');
    expect(conclusion).not.toHaveTextContent('已满足');
  });

  it('switches form fields by kind', async () => {
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);
    await screen.findByTestId('evidence-list');

    expect(screen.getByTestId('evidence-url')).toBeInTheDocument();
    expect(screen.queryByTestId('evidence-sha')).toBeNull();

    await userEvent.selectOptions(screen.getByTestId('evidence-kind'), 'commit');
    expect(screen.getByTestId('evidence-sha')).toBeInTheDocument();
    expect(screen.queryByTestId('evidence-url')).toBeNull();

    await userEvent.selectOptions(screen.getByTestId('evidence-kind'), 'test_result');
    expect(screen.getByTestId('evidence-test-name')).toBeInTheDocument();
    expect(screen.getByTestId('evidence-test-status')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByTestId('evidence-kind'), 'human_conclusion');
    expect(screen.getByTestId('evidence-verdict')).toBeInTheDocument();
    expect(screen.getByTestId('evidence-note')).toBeInTheDocument();
  });

  it('hides delete for other members', async () => {
    workItemsApi.acceptanceEvidence.mockResolvedValue({
      data: payload({
        items: [
          evidence({ id: 'ev-mine', created_by: 'u-me' }),
          evidence({ id: 'ev-other', created_by: 'u-other' }),
        ],
      }),
    });
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);

    await screen.findByTestId('evidence-ev-other');
    expect(screen.getByLabelText('删除证据 ev-mine')).toBeInTheDocument();
    expect(screen.queryByLabelText('删除证据 ev-other')).toBeNull();
  });

  it('submits the current revision with the evidence payload', async () => {
    workItemsApi.createAcceptanceEvidence.mockResolvedValue({ data: evidence({}) });
    render(<AcceptanceEvidencePanel workItemId="wi-1" revision={7} />);
    await screen.findByTestId('evidence-list');

    await userEvent.selectOptions(screen.getByTestId('evidence-kind'), 'commit');
    await userEvent.type(screen.getByTestId('evidence-sha'), 'abc1234');
    await userEvent.click(screen.getByTestId('evidence-submit'));

    await waitFor(() => expect(workItemsApi.createAcceptanceEvidence).toHaveBeenCalledWith('wi-1', {
      kind: 'commit',
      expected_revision: 7,
      sha: 'abc1234',
    }));
  });
});
