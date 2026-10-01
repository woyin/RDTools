export interface RecentWorkItem {
  id: string;
  key: string;
  title: string;
  project_id: string;
  viewed_at: number;
}

function storageKey(userId: string): string {
  return `rdtools:recent-work-items:${userId}`;
}

export function currentUserId(): string {
  try {
    const value = localStorage.getItem('user');
    if (!value) return 'session';
    const user = JSON.parse(value) as { id?: unknown };
    return typeof user.id === 'string' ? user.id : 'session';
  } catch {
    return 'session';
  }
}

export function readRecentWorkItems(userId: string, limit = 5): RecentWorkItem[] {
  try {
    const value = localStorage.getItem(storageKey(userId));
    if (!value) return [];
    const rows = JSON.parse(value) as RecentWorkItem[];
    if (!Array.isArray(rows)) return [];
    return rows
      .filter((item) => item && typeof item.id === 'string' && typeof item.key === 'string')
      .slice(0, limit);
  } catch {
    return [];
  }
}

export function rememberRecentWorkItem(
  userId: string,
  item: Omit<RecentWorkItem, 'viewed_at'>,
): RecentWorkItem[] {
  const next: RecentWorkItem[] = [
    { ...item, viewed_at: Date.now() },
    ...readRecentWorkItems(userId).filter((row) => row.id !== item.id),
  ].slice(0, 5);
  try {
    localStorage.setItem(storageKey(userId), JSON.stringify(next));
  } catch {
    // Recent navigation is a convenience and must not block opening an item.
  }
  return next;
}
