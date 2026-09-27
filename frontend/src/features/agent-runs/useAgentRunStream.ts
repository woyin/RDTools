/** R20: cursor-based replay and server-confirmed Agent Run state. */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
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
  cancel_requested?: boolean;
  approval_request_id?: string | null;
  error_code?: string | null;
  answer?: string | null;
  work_item_id?: string | null;
  repository_id?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
};

export type AgentRunConnectionState = 'idle' | 'connecting' | 'live' | 'stale' | 'terminal';

const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'timed_out']);
const POLL_INTERVAL_MS = 2500;

function isTerminalStatus(status: string | null | undefined): boolean {
  return Boolean(status && TERMINAL_STATUSES.has(status));
}

function getErrorMessage(err: unknown): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  return typeof detail === 'string' ? detail : '取消失败，请检查运行状态后重试';
}

export function useAgentRunStream(runId: string | null) {
  const [run, setRun] = useState<AgentRunDetail | null>(null);
  const [events, setEvents] = useState<AgentRunEvent[]>([]);
  const [lastSeq, setLastSeq] = useState(0);
  const [loading, setLoading] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState('');
  const [connectionState, setConnectionState] = useState<AgentRunConnectionState>('idle');

  const lastSeqRef = useRef(0);
  const runRef = useRef<AgentRunDetail | null>(null);
  const generationRef = useRef(0);
  const activeRunIdRef = useRef<string | null>(runId);
  const replayInFlight = useRef(new Set<number>());
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const isCurrent = useCallback((id: string, generation: number) => (
    generationRef.current === generation && activeRunIdRef.current === id
  ), []);

  const fetchRun = useCallback(async (id: string, generation: number) => {
    try {
      const res = await agentApi.get(id);
      if (!isCurrent(id, generation) || !res.data || res.data.id !== id) return;

      const nextRun = res.data as AgentRunDetail;
      runRef.current = nextRun;
      setRun(nextRun);
      if (isTerminalStatus(nextRun.status)) setConnectionState('terminal');
    } catch {
      if (isCurrent(id, generation) && !isTerminalStatus(runRef.current?.status)) {
        setConnectionState('stale');
      }
    }
  }, [isCurrent]);

  const pollEvents = useCallback(async (id: string, generation: number) => {
    if (!isCurrent(id, generation) || replayInFlight.current.has(generation)) return;
    replayInFlight.current.add(generation);
    const cursor = lastSeqRef.current;

    try {
      const res = await agentApi.replayEvents(id, cursor);
      if (!isCurrent(id, generation) || !res.data) return;

      const newEvents = (res.data.events ?? []) as AgentRunEvent[];
      setEvents((previous) => {
        const bySeq = new Map(previous.map((event) => [event.seq, event]));
        for (const event of newEvents) {
          if (event.seq > 0) bySeq.set(event.seq, event);
        }
        return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
      });

      const responseCursor = typeof res.data.last_seq === 'number' ? res.data.last_seq : cursor;
      const latestEventSeq = newEvents.reduce((highest, event) => Math.max(highest, event.seq), cursor);
      const nextCursor = Math.max(cursor, responseCursor, latestEventSeq);
      lastSeqRef.current = nextCursor;
      setLastSeq(nextCursor);

      if (!isTerminalStatus(runRef.current?.status)) setConnectionState('live');
    } catch {
      if (isCurrent(id, generation) && !isTerminalStatus(runRef.current?.status)) {
        setConnectionState('stale');
      }
    } finally {
      replayInFlight.current.delete(generation);
    }
  }, [isCurrent]);

  useLayoutEffect(() => {
    const generation = generationRef.current + 1;
    generationRef.current = generation;
    activeRunIdRef.current = runId;
    replayInFlight.current.clear();
    lastSeqRef.current = 0;
    runRef.current = null;
    setRun(null);
    setEvents([]);
    setLastSeq(0);
    setError('');
    setCancelling(false);
    setLoading(Boolean(runId));
    setConnectionState(runId ? 'connecting' : 'idle');

    if (!runId) {
      return () => {
        if (generationRef.current === generation) generationRef.current += 1;
      };
    }

    void fetchRun(runId, generation).finally(() => {
      if (isCurrent(runId, generation)) setLoading(false);
    });
    void pollEvents(runId, generation);
    intervalRef.current = setInterval(() => {
      void fetchRun(runId, generation);
      void pollEvents(runId, generation);
    }, POLL_INTERVAL_MS);

    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
      intervalRef.current = null;
      if (generationRef.current === generation) generationRef.current += 1;
    };
  }, [runId, fetchRun, pollEvents, isCurrent]);

  useEffect(() => {
    if (isTerminalStatus(run?.status) && intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, [run?.status]);

  const refresh = useCallback(() => {
    if (!runId) return;
    const generation = generationRef.current;
    void fetchRun(runId, generation);
    void pollEvents(runId, generation);
  }, [runId, fetchRun, pollEvents]);

  const requestCancel = useCallback(async () => {
    if (!runId || cancelling || runRef.current?.cancel_requested) return;
    const generation = generationRef.current;
    setCancelling(true);
    setError('');
    try {
      const res = await agentApi.cancel(runId);
      if (!isCurrent(runId, generation)) return;

      const result = res.data as { status?: string; cancel_requested?: boolean } | undefined;
      if (result) {
        const previous = runRef.current;
        if (previous?.id === runId) {
          const next: AgentRunDetail = {
            ...previous,
            cancel_requested: result.cancel_requested
              ?? (result.status === 'cancel_requested' || previous.cancel_requested),
          };
          if (result.status && isTerminalStatus(result.status)) next.status = result.status;
          runRef.current = next;
          setRun(next);
          if (isTerminalStatus(next.status)) setConnectionState('terminal');
        }
      } else {
        await fetchRun(runId, generation);
      }
    } catch (err: unknown) {
      if (isCurrent(runId, generation)) setError(getErrorMessage(err));
    } finally {
      if (isCurrent(runId, generation)) setCancelling(false);
    }
  }, [runId, cancelling, isCurrent, fetchRun]);

  return {
    run,
    events,
    lastSeq,
    loading,
    cancelling,
    error,
    connectionState,
    requestCancel,
    refresh,
  };
}
