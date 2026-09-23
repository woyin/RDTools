/** R20: hook for managing agent runs with cursor-based event replay and cancel affordance. */

import { useState, useEffect, useCallback, useRef } from 'react';
import { agentApi } from '../../api/client';

export type AgentRunEvent = {
  id: number;
  seq: number;
  type: string;
  payload: Record<string, unknown>;
  attempt?: number;
};

export type AgentRunDetail = {
  id: string;
  goal: string;
  status: string;
  step_count: number;
  work_item_id?: string | null;
  repository_id?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
};

export function useAgentRunStream(runId: string | null) {
  const [run, setRun] = useState<AgentRunDetail | null>(null);
  const [events, setEvents] = useState<AgentRunEvent[]>([]);
  const [lastSeq, setLastSeq] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string>('');

  const lastSeqRef = useRef(0);
  lastSeqRef.current = lastSeq;

  const fetchRun = useCallback(async (id: string) => {
    try {
      const res = await agentApi.get(id);
      if (res.data) {
        setRun(res.data);
      }
    } catch {
      /* ignore */
    }
  }, []);

  const pollEvents = useCallback(async (id: string) => {
    try {
      const res = await agentApi.replayEvents(id, lastSeqRef.current);
      if (res.data?.events?.length) {
        const newEvents: AgentRunEvent[] = res.data.events;
        setEvents((prev) => {
          const seen = new Set(prev.map((e) => e.seq));
          const unique = newEvents.filter((e) => !seen.has(e.seq));
          return [...prev, ...unique];
        });
        if (res.data.last_seq !== undefined) {
          setLastSeq(res.data.last_seq);
        }
      }
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    if (!runId) {
      setRun(null);
      setEvents([]);
      setLastSeq(0);
      return;
    }

    setLoading(true);
    fetchRun(runId).finally(() => setLoading(false));
    pollEvents(runId);

    const interval = setInterval(() => {
      fetchRun(runId);
      pollEvents(runId);
    }, 2500);

    return () => clearInterval(interval);
  }, [runId, fetchRun, pollEvents]);

  const requestCancel = async () => {
    if (!runId) return;
    setCancelling(true);
    setError('');
    try {
      await agentApi.cancel(runId);
      setRun((prev) => (prev ? { ...prev, status: 'cancelled' } : null));
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '取消失败');
    } finally {
      setCancelling(false);
    }
  };

  return {
    run,
    events,
    loading,
    cancelling,
    error,
    requestCancel,
    refresh: () => {
      if (runId) {
        fetchRun(runId);
        pollEvents(runId);
      }
    },
  };
}
