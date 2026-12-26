import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DeliveryProofPanel, { type DeliveryProof } from '../../components/DeliveryProofPanel';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn() },
}));

const mockedGet = vi.mocked(api.get);

function makeProof(overrides: Partial<DeliveryProof> = {}): DeliveryProof {
  return {
    work_item_id: 'item-1',
    project_id: 'proj-1',
    generated_at: '2026-01-02T03:04:05Z',
    status: 'passed',
    target_commit: '2222222222222222222222222222222222222222',
    ci: {
      status: 'passed',
      target_commit: '2222222222222222222222222222222222222222',
      checks: [
        {
          id: 'check-1',
          source: 'delivery_check_attempt',
          integration_id: 'int-1',
          repository_id: 'repo-1',
          pull_request_number: 42,
          commit_sha: '2222222222222222222222222222222222222222',
          check_name: 'ci/test',
          status: 'completed',
          conclusion: 'success',
          details_url: 'https://ci.example.test/run/1?token=secret#frag',
          provider_run_id: 'run-1',
          attempt_number: 1,
          completed_at: '2026-01-02T02:00:00Z',
          updated_at: '2026-01-02T02:00:00Z',
          state: 'passed',
          stale: false,
        },
        {
          id: 'check-old',
          source: 'delivery_check_attempt',
          integration_id: 'int-1',
          repository_id: 'repo-1',
          pull_request_number: 42,
          commit_sha: '1111111111111111111111111111111111111111',
          check_name: 'ci/old',
          status: 'completed',
          conclusion: 'failure',
          details_url: 'javascript:alert(1)',
          provider_run_id: 'run-old',
          attempt_number: 1,
          completed_at: '2026-01-01T02:00:00Z',
          updated_at: '2026-01-01T02:00:00Z',
          state: 'stale',
          stale: true,
        },
      ],
    },
    tests: {
      status: 'passed',
      runs: [
        {
          id: 'run-test-1',
          name: 'E13 run',
          status: 'passed',
          started_at: '2026-01-02T01:00:00Z',
          completed_at: '2026-01-02T01:05:00Z',
          updated_at: '2026-01-02T01:05:00Z',
        },
      ],
      results: [
        {
          id: 'result-1',
          run_id: 'run-test-1',
          work_item_id: 'item-1',
          status: 'passed',
          executed_at: '2026-01-02T01:04:00Z',
          updated_at: '2026-01-02T01:04:00Z',
        },
      ],
    },
    coverage: {
      status: 'passed',
      total: 2,
      covered: 2,
      missing_ids: [],
      test_case_ids: ['case-1'],
    },
    release: {
      status: 'passed',
      records: [
        {
          id: 'rel-1',
          name: 'E13 release',
          version: '1.0',
          status: 'released',
          release_item_id: 'ri-1',
          release_item_status: 'verified',
          released_at: '2026-01-02T02:30:00Z',
          target_date: '2026-01-03T00:00:00Z',
          updated_at: '2026-01-02T02:30:00Z',
        },
      ],
    },
    artifacts: {
      status: 'passed',
      items: [
        {
          id: 'art-1',
          kind: 'patch',
          sha256: 'abc123',
          size_bytes: 2048,
          trust_source: 'trusted_runner',
          repository_id: 'repo-1',
          run_id: 'run-test-1',
          work_item_id: 'item-1',
          base_revision: '1111111111111111111111111111111111111111',
          head_revision: '2222222222222222222222222222222222222222',
          target_tree: 'tree-1',
          created_at: '2026-01-02T01:10:00Z',
          updated_at: '2026-01-02T01:10:00Z',
          state: 'passed',
          publications: [
            {
              id: 'pub-1',
              artifact_id: 'art-1',
              repository_id: 'repo-1',
              status: 'succeeded',
              provider: 'github',
              target_branch: 'main',
              provider_pr_url: 'https://github.com/acme/repo/pull/7?token=secret',
              error_code: null,
              created_at: '2026-01-02T01:20:00Z',
              updated_at: '2026-01-02T01:21:00Z',
            },
          ],
        },
      ],
    },
    missing: [],
    ...overrides,
  };
}

beforeEach(() => {
  mockedGet.mockReset();
});

describe('DeliveryProofPanel', () => {
  it('shows an empty state for null or undefined proof', () => {
    const { rerender } = render(<DeliveryProofPanel proof={null} />);
    expect(screen.getByTestId('delivery-proof-empty')).toHaveTextContent('暂无交付证明');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    rerender(<DeliveryProofPanel />);
    expect(screen.getByTestId('delivery-proof-empty')).toBeInTheDocument();
  });

  it('renders all Go delivery proof sections, commit correspondence and artifacts', () => {
    render(<DeliveryProofPanel proof={makeProof()} />);

    expect(screen.getByRole('heading', { name: /交付证明/ })).toBeInTheDocument();
    expect(screen.getByTestId('delivery-proof-commit')).toHaveTextContent('2222222222222222222222222222222222222222');
    expect(screen.getByTestId('delivery-proof-ci')).toHaveTextContent('ci/test');
    expect(screen.getByTestId('delivery-proof-ci')).toHaveTextContent('与目标提交一致');
    expect(screen.getByTestId('delivery-proof-ci')).toHaveTextContent('过期证据');
    expect(screen.getByTestId('delivery-proof-stale')).toHaveTextContent('提交不匹配');
    expect(screen.getByTestId('delivery-proof-tests')).toHaveTextContent('E13 run');
    expect(screen.getByTestId('delivery-proof-tests')).toHaveTextContent('result-1');
    expect(screen.getByTestId('delivery-proof-coverage')).toHaveTextContent('2');
    expect(screen.getByTestId('delivery-proof-coverage')).toHaveTextContent('case-1');
    expect(screen.getByTestId('delivery-proof-release')).toHaveTextContent('E13 release');
    expect(screen.getByTestId('delivery-proof-artifacts')).toHaveTextContent('patch');
    expect(screen.getByTestId('delivery-proof-artifacts')).toHaveTextContent('github');
    expect(screen.getByTestId('delivery-proof-artifacts')).toHaveTextContent('main');
    expect(screen.getByTestId('delivery-proof-artifacts')).toHaveTextContent('2.0 KB');
  });

  it('filters unsafe links and strips query/fragment from safe links', () => {
    render(<DeliveryProofPanel proof={makeProof()} />);

    const links = screen.getAllByRole('link');
    const hrefs = links.map((link) => link.getAttribute('href'));
    expect(hrefs).toContain('https://ci.example.test/run/1');
    expect(hrefs).toContain('https://github.com/acme/repo/pull/7');
    expect(hrefs.every((href) => href?.startsWith('http://') || href?.startsWith('https://'))).toBe(true);
    expect(hrefs.some((href) => href?.includes('secret') || href?.includes('token'))).toBe(false);
    expect(screen.queryByRole('link', { name: /javascript:/i })).not.toBeInTheDocument();
  });

  it('does not render credential-bearing or non-http links as anchors', () => {
    const proof = makeProof();
    proof.ci.checks[0].details_url = 'https://user:pass@ci.example.test/run/1';
    proof.artifacts.items[0].publications[0].provider_pr_url = 'data:text/html,<script>alert(1)</script>';
    render(<DeliveryProofPanel proof={proof} />);

    expect(screen.queryByRole('link', { name: /查看 CI 运行详情/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /查看发布 PR/ })).not.toBeInTheDocument();
    expect(screen.getAllByText('查看 CI 运行详情').length).toBeGreaterThan(0);
    expect(screen.getByText('查看发布 PR')).toBeInTheDocument();
  });

  it('treats unknown, missing and stale evidence as not passed', () => {
    const proof = makeProof({
      status: 'unknown',
      target_commit: null,
      ci: { status: 'unknown', target_commit: null, checks: [] },
      tests: { status: 'missing', runs: [], results: [] },
      coverage: { status: 'missing', total: 1, covered: 0, missing_ids: ['ac-2'], test_case_ids: [] },
      release: { status: 'unknown', records: [] },
      artifacts: { status: 'unknown', items: [] },
      missing: ['ci', 'tests', 'coverage', 'release', 'artifacts'],
    });
    render(<DeliveryProofPanel proof={proof} />);

    expect(screen.getByTestId('delivery-proof-unknown-note')).toHaveTextContent('未知');
    expect(screen.getByTestId('delivery-proof-unknown-note')).toHaveTextContent('未知不视为通过');
    expect(within(screen.getByTestId('delivery-proof-ci')).getByText('未知')).toBeInTheDocument();
    expect(within(screen.getByTestId('delivery-proof-tests')).getByText('缺失')).toBeInTheDocument();
    expect(screen.getByTestId('delivery-proof-coverage')).toHaveTextContent('ac-2');
    expect(screen.getByTestId('delivery-proof-missing')).toHaveTextContent('持续集成');
  });

  it('uses dark-mode and accessible classes', () => {
    render(<DeliveryProofPanel proof={makeProof()} />);
    const panel = screen.getByTestId('delivery-proof-panel');
    expect(panel.className).toContain('dark:');
    expect(screen.getByRole('region', { name: '交付证明' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '刷新交付证明' })).toBeInTheDocument();
  });

  it('refreshes through the shared api client and shows errors on failure', async () => {
    const user = userEvent.setup();
    mockedGet.mockRejectedValueOnce(new Error('网络不可用'));
    render(<DeliveryProofPanel proof={makeProof()} />);

    await user.click(screen.getByRole('button', { name: '刷新交付证明' }));
    expect(await screen.findByTestId('delivery-proof-error')).toHaveTextContent('网络不可用');
    expect(mockedGet).toHaveBeenCalledWith('/ai-governance/work-items/item-1/coding-evidence');
    expect(screen.getByTestId('delivery-proof-ci')).toHaveTextContent('ci/test');

    const refreshed = makeProof({ tests: { status: 'failed', runs: [], results: [] }, status: 'failed' });
    mockedGet.mockResolvedValueOnce({ data: { delivery_proof: refreshed } });
    await user.click(screen.getByRole('button', { name: '刷新交付证明' }));
    await waitFor(() => expect(screen.getByTestId('delivery-proof-tests')).toHaveTextContent('失败'));
    expect(screen.queryByTestId('delivery-proof-error')).not.toBeInTheDocument();
  });

  it('reports malformed refresh responses without replacing evidence', async () => {
    const user = userEvent.setup();
    mockedGet.mockResolvedValueOnce({ data: { delivery_proof: null } });
    render(<DeliveryProofPanel proof={makeProof()} />);

    await user.click(screen.getByRole('button', { name: '刷新交付证明' }));
    expect(await screen.findByTestId('delivery-proof-error')).toHaveTextContent('delivery_proof');
    expect(screen.getByTestId('delivery-proof-ci')).toHaveTextContent('ci/test');
  });

  it('isolates state when switching work items and ignores stale refresh responses', async () => {
    let resolveOld: (value: unknown) => void = () => undefined;
    const oldResponse = new Promise((resolve) => { resolveOld = resolve; });
    mockedGet.mockImplementationOnce(() => oldResponse);
    const user = userEvent.setup();
    const { rerender } = render(<DeliveryProofPanel proof={makeProof()} />);

    await user.click(screen.getByRole('button', { name: '刷新交付证明' }));
    expect(screen.getByRole('button', { name: '刷新交付证明' })).toBeDisabled();

    const newProof = makeProof({ work_item_id: 'item-2', target_commit: '9999999999999999999999999999999999999999' });
    rerender(<DeliveryProofPanel proof={newProof} />);
    expect(screen.getByTestId('delivery-proof-commit')).toHaveTextContent('9999999999999999999999999999999999999999');
    expect(screen.queryByTestId('delivery-proof-error')).not.toBeInTheDocument();

    await act(async () => {
      resolveOld({ data: { delivery_proof: makeProof({ work_item_id: 'item-1', target_commit: '1111111111111111111111111111111111111111' }) } });
      await Promise.resolve();
    });
    expect(screen.getByTestId('delivery-proof-commit')).toHaveTextContent('9999999999999999999999999999999999999999');
    expect(screen.getByTestId('delivery-proof-commit')).not.toHaveTextContent('1111111111111111111111111111111111111111');
  });
});
