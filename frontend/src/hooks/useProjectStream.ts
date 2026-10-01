/**
 * JR-U10: project event stream subscription (SSE).
 *
 * - EventSource authenticates via ?token= (EventSource cannot send headers;
 *   the endpoint validates project visibility before the first byte).
 * - On reconnect the browser resends Last-Event-ID automatically and the
 *   server replays from the composite (created_at, id) cursor, so a
 *   disconnect never loses events (duplicates are possible by design —
 *   dedupe by event.id when it matters).
 * - Events triggered by the current user are suppressed (own edits must not
 *   bounce the UI); the user id comes from the localStorage auth cache so
 *   this hook does not depend on the AuthProvider. Extra `skipUserIds`
 *   entries are honoured too.
 */

import { useEffect, useRef } from 'react';

export interface ProjectStreamEvent {
  id: string;
  type: string | null;
  action: string | null;
  entity_type: string | null;
  entity_id: string | null;
  entity_title: string | null;
  project_id: string | null;
  user_id: string | null;
  created_at: string | null;
}

interface UseProjectStreamOptions {
  enabled?: boolean;
  /** Additional user ids whose events are suppressed (as strings). */
  skipUserIds?: string[];
  onEvent: (event: ProjectStreamEvent) => void;
}

/** Current user id from the auth cache (same cache useAuth reads). */
function readSelfUserId(): string | null {
  try {
    const cached = localStorage.getItem('user');
    if (!cached) return null;
    const parsed = JSON.parse(cached) as { id?: unknown };
    return typeof parsed.id === 'string' ? parsed.id : null;
  } catch {
    return null;
  }
}

export function useProjectStream(
  projectId: string | null | undefined,
  { enabled = true, skipUserIds, onEvent }: UseProjectStreamOptions,
): void {
  const onEventRef = useRef(onEvent);
  const skipRef = useRef<string[] | undefined>(skipUserIds);

  useEffect(() => {
    onEventRef.current = onEvent;
    skipRef.current = skipUserIds;
  });

  useEffect(() => {
    if (!enabled || !projectId) return undefined;
    const token = localStorage.getItem('token');
    if (!token) return undefined;
    const selfUserId = readSelfUserId();

    const source = new EventSource(
      `/api/v1/events/projects/${projectId}/stream?token=${encodeURIComponent(token)}`,
    );

    const handle = (raw: MessageEvent) => {
      let event: ProjectStreamEvent;
      try {
        event = JSON.parse(raw.data) as ProjectStreamEvent;
      } catch {
        return;
      }
      if (event.user_id) {
        if (selfUserId && event.user_id === selfUserId) return;
        const skip = skipRef.current ?? [];
        if (skip.includes(event.user_id)) return;
      }
      onEventRef.current(event);
    };

    // The server names each SSE event after the entity type; a default
    // `message` listener is kept for untyped events.
    source.onmessage = handle;
    source.addEventListener('work_item', handle as EventListener);
    source.addEventListener('comment', handle as EventListener);

    return () => {
      source.close();
    };
  }, [enabled, projectId]);
}
