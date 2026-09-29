"""Chinese email templates for notification mails (JR-U09).

Pure functions: no database, no settings, no network. Both an HTML and a
plain-text body are rendered for every mail.
"""

from __future__ import annotations

from html import escape

PREFERENCES_PATH = "/notifications"


def _item_link(base_url: str, link: str | None) -> str:
    if not link:
        return base_url.rstrip("/")
    if link.startswith("http://") or link.startswith("https://"):
        return link
    return base_url.rstrip("/") + link


def render_email_subject(prefix: str, title: str) -> str:
    return f"[RDTools] {prefix}：{title}"


def render_email_text(
    *,
    prefix: str,
    title: str,
    message: str,
    link: str | None,
    base_url: str,
) -> str:
    item_url = _item_link(base_url, link)
    prefs_url = base_url.rstrip("/") + PREFERENCES_PATH
    lines = [
        f"{prefix}：{title}",
        "",
        message,
        "",
        f"查看详情：{item_url}",
        f"通知偏好设置：{prefs_url}",
        "",
        "本邮件由 RDTools 自动发送，请勿直接回复。",
    ]
    return "\n".join(lines)


def render_email_html(
    *,
    prefix: str,
    title: str,
    message: str,
    link: str | None,
    base_url: str,
) -> str:
    item_url = _item_link(base_url, link)
    prefs_url = base_url.rstrip("/") + PREFERENCES_PATH
    title_html = escape(title)
    prefix_html = escape(prefix)
    message_html = escape(message).replace("\n", "<br/>")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
  <body style="font-family: -apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif; color: #1f2937; margin: 0; padding: 24px; background: #f9fafb;">
    <div style="max-width: 560px; margin: 0 auto; background: #ffffff; border-radius: 8px; padding: 24px;">
      <p style="margin: 0 0 4px; font-size: 13px; color: #6b7280;">{prefix_html}</p>
      <h1 style="margin: 0 0 16px; font-size: 18px;">{title_html}</h1>
      <div style="font-size: 14px; line-height: 1.6;">{message_html}</div>
      <p style="margin: 24px 0 8px;">
        <a href="{escape(item_url)}" style="color: #2563eb;">查看详情</a>
        &nbsp;·&nbsp;
        <a href="{escape(prefs_url)}" style="color: #6b7280;">通知偏好设置</a>
      </p>
      <p style="margin: 16px 0 0; font-size: 12px; color: #9ca3af;">本邮件由 RDTools 自动发送，请勿直接回复。</p>
    </div>
  </body>
</html>"""
