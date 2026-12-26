import { useEffect, useRef, useState } from 'react';

export interface ProjectSSEEvent {
  id?: string;
  type?: string;
  action?: string;
  entity_type?: string;
  entity_id?: string;
  created_at?: string;
  details?: Record<string, unknown>;
}

/**
 * Subscribe to the project's live SSE event stream (/api/v1/events/projects/{id}/stream)
 * for real-time board and work-item updates.
 */
export function useProjectEvents(
  projectId: string | null | undefined,
  onEvent?: (event: ProjectSSEEvent) => void
) {
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<ProjectSSEEvent | null>(null);
  const handlerRef = useRef(onEvent);
  useEffect(() => {
    handlerRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    if (!projectId || typeof EventSource === 'undefined') return undefined;
    const token = localStorage.getItem('token');
    const url = `/api/v1/events/projects/${encodeURIComponent(projectId)}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    const es = new EventSource(url);
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data) as ProjectSSEEvent;
        setLastEvent(parsed);
        handlerRef.current?.(parsed);
      } catch {
        // Ignore heartbeat or non-JSON frames
      }
    };
    return () => {
      setConnected(false);
      es.close();
    };
  }, [projectId]);

  return { connected, lastEvent };
}
