/** Explain both string errors and FastAPI's structured validation errors. */
export function describeApiError(error: unknown, fallback = '请求失败，请重试'): string {
  const data = (error as { response?: { data?: { detail?: unknown; code?: unknown; message?: unknown } } })
    ?.response?.data;
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((entry) => {
    const value = entry as { loc?: unknown[]; msg?: string };
    return `${value.loc?.join('.') || '请求'}：${value.msg || '输入无效'}`;
  }).join('；');
  if (detail && typeof detail === 'object' && 'message' in detail) return String(detail.message);
  // AI failures are returned as a top-level {code, message} body (R6-F01), so
  // the user sees the explicit error code instead of a generic message.
  if (data && typeof data === 'object' && typeof data.message === 'string') {
    return typeof data.code === 'string' ? `${data.message}（${data.code}）` : data.message;
  }
  return error instanceof Error && error.message ? error.message : fallback;
}
