/** Explain both string errors and FastAPI's structured validation errors. */
export function describeApiError(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((entry) => {
    const value = entry as { loc?: unknown[]; msg?: string };
    return `${value.loc?.join('.') || '请求'}：${value.msg || '输入无效'}`;
  }).join('；');
  if (detail && typeof detail === 'object' && 'message' in detail) return String(detail.message);
  return error instanceof Error ? error.message : '请求失败，请重试';
}
