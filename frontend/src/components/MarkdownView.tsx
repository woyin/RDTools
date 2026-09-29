/**
 * JR-U02: sanitized Markdown rendering.
 *
 * Markdown is parsed with `marked` (GFM: tables / task lists / code) and
 * always passed through DOMPurify before insertion. Mention tokens
 * (`@[显示名](user:uuid)`) render as plain user chips, and attachment
 * images (`![alt](attachment:<id>)`) are resolved into authenticated
 * object URLs so pasted screenshots stay visible on the detail page.
 */
import { useEffect, useRef, useState } from 'react';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import { attachmentsApi } from '../api/client';

const MENTION_TOKEN = /@\[([^\]\n]+)\]\(user:([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})\)/g;
const ATTACHMENT_IMAGE_TOKEN = /!\[([^\]]*)\]\(attachment:([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})\)/g;

marked.setOptions({ gfm: true, breaks: true });

/** Replace app-specific tokens with inert HTML before markdown parsing. */
function preprocess(content: string): string {
  return content
    .replace(MENTION_TOKEN, (_m, name: string, id: string) =>
      `<span class="mention" data-user-id="${id}">@${name}</span>`)
    .replace(ATTACHMENT_IMAGE_TOKEN, (_m, alt: string, id: string) =>
      `<img alt="${alt}" data-attachment-id="${id}">`);
}

/** Sanitized HTML for a markdown string; XSS payloads never survive. */
export function renderMarkdown(content: string | null | undefined): string {
  const html = marked.parse(preprocess(content ?? ''), { async: false });
  return DOMPurify.sanitize(html, { ALLOWED_URI_REGEXP: /^(?:https?|mailto|attachment):/i });
}

export default function MarkdownView({ content, className, testId }: {
  content: string | null | undefined;
  className?: string;
  testId?: string;
}) {
  const [html] = useState(() => renderMarkdown(content));
  const containerRef = useRef<HTMLDivElement | null>(null);

  // Resolve attachment: images into authenticated object URLs.
  useEffect(() => {
    const root = containerRef.current;
    if (!root) return;
    const created: string[] = [];
    let cancelled = false;
    const images = Array.from(root.querySelectorAll('img[data-attachment-id]'));
    images.forEach((img) => {
      const id = img.getAttribute('data-attachment-id');
      if (!id || img.getAttribute('src')) return;
      attachmentsApi
        .download(id)
        .then((response) => {
          if (cancelled) return;
          const blob = response.data as Blob;
          const url = URL.createObjectURL(blob);
          created.push(url);
          img.setAttribute('src', url);
        })
        .catch(() => img.setAttribute('alt', '（附件加载失败）'));
    });
    return () => {
      cancelled = true;
      created.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [html]);

  return (
    <div
      ref={containerRef}
      className={`markdown-view ${className ?? ''}`}
      data-testid={testId}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
