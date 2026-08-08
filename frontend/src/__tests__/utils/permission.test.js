import { describe, it, expect } from 'vitest';
import { permissionKey } from '../../utils/permission';

describe('permissionKey', () => {
  it('builds a composite key', () => {
    expect(permissionKey('admin', 'projects', 'edit')).toBe('admin:projects:edit');
  });

  it('handles empty values', () => {
    expect(permissionKey('', '', '')).toBe('::');
  });
});
