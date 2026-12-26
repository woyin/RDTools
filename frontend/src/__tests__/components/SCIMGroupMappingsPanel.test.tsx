import { cleanup, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import SCIMGroupMappingsPanel from '../../components/SCIMGroupMappingsPanel';
import { scimGroupMappingsApi } from '../../api/client';

const authState = vi.hoisted(() => ({ role: 'admin' as string | undefined }));

vi.mock('../../hooks/useAuth', () => ({
  default: () => ({ user: { role: authState.role } }),
}));

vi.mock('../../api/client', () => ({
  scimGroupMappingsApi: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
}));

const mockList = vi.mocked(scimGroupMappingsApi.list);
const mockCreate = vi.mocked(scimGroupMappingsApi.create);
const mockRemove = vi.mocked(scimGroupMappingsApi.remove);

const orgA = '11111111-1111-4111-8111-111111111111';
const team1 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const mapping1 = {
  id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
  organization_id: orgA,
  team_id: team1,
  external_id: 'eng',
  display_name: 'Engineering',
  provisioned_by: 'admin',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
};

const organizations = [{ id: orgA, name: '组织A' }];

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  authState.role = 'admin';
  mockList.mockResolvedValue({ data: { items: [mapping1] } } as never);
});

describe('SCIMGroupMappingsPanel', () => {
  it('hides the panel from non-admins and never calls the API', () => {
    authState.role = 'developer';
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    expect(screen.getByTestId('scim-mapping-guard')).toBeInTheDocument();
    expect(screen.queryByTestId('scim-mapping-panel')).not.toBeInTheDocument();
    expect(mockList).not.toHaveBeenCalled();
  });

  it('lists existing mappings for admins', async () => {
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    await waitFor(() => expect(screen.getByText('eng')).toBeInTheDocument());
    expect(screen.getByText('Engineering')).toBeInTheDocument();
    expect(screen.getByText('admin')).toBeInTheDocument();
    expect(screen.getAllByText('组织A').length).toBeGreaterThanOrEqual(2);
    expect(mockList).toHaveBeenCalledTimes(1);
  });

  it('validates team UUID and external_id locally before creating', async () => {
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    await waitFor(() => expect(mockList).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('目标组织'), { target: { value: orgA } });
    fireEvent.change(screen.getByLabelText('团队 ID'), { target: { value: 'not-a-uuid' } });
    fireEvent.change(screen.getByLabelText('external_id'), { target: { value: 'eng' } });
    fireEvent.click(screen.getByText('创建映射'));
    expect(await screen.findByRole('alert')).toHaveTextContent('团队 ID 必须为 UUID');
    expect(mockCreate).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('团队 ID'), { target: { value: team1 } });
    fireEvent.change(screen.getByLabelText('external_id'), { target: { value: '  ' } });
    fireEvent.click(screen.getByText('创建映射'));
    expect(await screen.findByRole('alert')).toHaveTextContent('external_id 不能为空');
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('creates a mapping with the real client and reloads the list', async () => {
    mockCreate.mockResolvedValue({ data: mapping1 } as never);
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    await waitFor(() => expect(mockList).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('目标组织'), { target: { value: orgA } });
    fireEvent.change(screen.getByLabelText('团队 ID'), { target: { value: team1 } });
    fireEvent.change(screen.getByLabelText('external_id'), { target: { value: 'eng' } });
    fireEvent.change(screen.getByLabelText('显示名'), { target: { value: 'Engineering' } });
    fireEvent.click(screen.getByText('创建映射'));

    await waitFor(() => expect(mockCreate).toHaveBeenCalledWith({
      organization_id: orgA,
      team_id: team1,
      external_id: 'eng',
      display_name: 'Engineering',
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('已创建 SCIM 组映射');
    expect(mockList).toHaveBeenCalledTimes(2);
  });

  it('deletes a mapping by id and reports failure details', async () => {
    mockRemove.mockResolvedValue({ data: null } as never);
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    await waitFor(() => expect(screen.getByText('eng')).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText('删除映射 eng'));
    await waitFor(() => expect(mockRemove).toHaveBeenCalledWith(mapping1.id));
    expect(await screen.findByRole('status')).toHaveTextContent('团队与成员保留');
  });

  it('surfaces API errors without clearing the form', async () => {
    mockCreate.mockRejectedValue({ response: { data: { detail: '该团队已有组织映射' } } });
    render(<SCIMGroupMappingsPanel organizations={organizations} />);
    await waitFor(() => expect(mockList).toHaveBeenCalled());

    fireEvent.change(screen.getByLabelText('目标组织'), { target: { value: orgA } });
    fireEvent.change(screen.getByLabelText('团队 ID'), { target: { value: team1 } });
    fireEvent.change(screen.getByLabelText('external_id'), { target: { value: 'eng' } });
    fireEvent.click(screen.getByText('创建映射'));

    expect(await screen.findByRole('alert')).toHaveTextContent('该团队已有组织映射');
    expect((screen.getByLabelText('external_id') as HTMLInputElement).value).toBe('eng');
  });
});
