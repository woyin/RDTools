/** R6-F01: an AI failure must be shown with its explicit code, never replaced
 * by a template draft, and the shared helper must keep the raw text visible. */
import { describe, expect, it } from 'vitest';
import { describeApiError } from '../../lib/apiError';

describe('describeApiError', () => {
  it('surfaces the explicit AI error code and message from a top-level body', () => {
    const error = {
      response: {
        data: {
          code: 'ai_invalid_po_response',
          message: '上游 AI 返回的验收规格少于 3 条，未生成草稿；原始输入已保留，请重试。',
          raw_input_preserved: true,
        },
      },
    };
    const text = describeApiError(error, '兜底文案');
    expect(text).toContain('上游 AI 返回的验收规格少于 3 条');
    expect(text).toContain('ai_invalid_po_response');
    expect(text).not.toBe('兜底文案');
  });

  it('keeps the caller fallback when there is no response body', () => {
    expect(describeApiError(new Error(''), '原始输入已保留')).toBe('原始输入已保留');
    expect(describeApiError(undefined, '原始输入已保留')).toBe('原始输入已保留');
  });

  it('explains FastAPI string and validation details', () => {
    expect(describeApiError({ response: { data: { detail: '字段错误' } } })).toBe('字段错误');
    expect(describeApiError({
      response: { data: { detail: [{ loc: ['body', 'title'], msg: '必填' }] } },
    })).toBe('body.title：必填');
  });
});
