#!/usr/bin/env node
// OSS06 文档门户构建脚本（专属范围：docs/site/ 与 scripts/build-oss-site*）
// 零第三方依赖、零网络：读取公开仓库内明确公开的 Markdown，生成静态 HTML、站内检索索引与资源文件。
//
// 用法:
//   node scripts/build-oss-site.mjs [--out <dir>] [--stitch <dir>] [--demo-app <dir>]
//   --out      构建输出目录，默认 <tmp>/rdtools-oss-site（每次清空重建）
//   --stitch   把构建产物复制到目标站点根（例如 frontend/dist-demo）
//   --demo-app 额外把前端演示产物复制到 <stitch>/demo/
import { mkdir, readFile, writeFile, rm, cp, access, stat } from "node:fs/promises";
import { constants as FS } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { repo, site, groups, pages, repolinks } from "../docs/site/site.config.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const assetsDir = path.join(root, "docs/site/assets");

function parseArgs(argv) {
  const out = { out: path.join(os.tmpdir(), "rdtools-oss-site"), stitch: null, demoApp: null };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--out" && argv[i + 1]) out.out = path.resolve(argv[++i]);
    else if (arg === "--stitch" && argv[i + 1]) out.stitch = path.resolve(argv[++i]);
    else if (arg === "--demo-app" && argv[i + 1]) out.demoApp = path.resolve(argv[++i]);
    else throw new Error("unknown argument: " + arg);
  }
  if (out.demoApp && !out.stitch) throw new Error("--demo-app requires --stitch");
  return out;
}

const escapeHtml = (value) =>
  String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

const slugify = (text) =>
  String(text)
    .toLowerCase()
    .replace(/[\u0000-\u001f"'<>]/g, "")
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-+|-+$/g, "") || "section";

const pageSlugs = new Set(pages.map((p) => p.slug));

function uniqueId(base, used) {
  let id = base;
  let n = 2;
  while (used.has(id)) id = base + "-" + n++;
  used.add(id);
  return id;
}

function pageHref(currentSlug, targetSlug, hash) {
  if (currentSlug === "index") {
    const base = targetSlug === "index" ? "index.html" : "docs/" + targetSlug + ".html";
    return hash ? base + "#" + hash : base;
  }
  if (targetSlug === currentSlug) return hash ? "#" + hash : "";
  const base = targetSlug === "index" ? "../index.html" : targetSlug + ".html";
  return hash ? base + "#" + hash : base;
}

function demoHref(currentSlug) {
  return currentSlug === "index" ? "demo/" : "../demo/";
}

function githubUrl(repoPath) {
  const isDir = repoPath.endsWith("/");
  const clean = repoPath.replace(/\/+$/, "");
  const kind = isDir ? "tree" : "blob";
  return "https://github.com/" + repo.owner + "/" + repo.name + "/" + kind + "/" + repo.branch + "/" + clean;
}

// 解析 Markdown 链接：仓库文档 -> 站点页或 GitHub；站点自有页 -> 站点页；其余保留。
function resolveLink(rawUrl, ctx) {
  const url = rawUrl.trim();
  if (/^(https?:|mailto:)/i.test(url)) return { href: url, external: true };
  if (url.startsWith("#")) return { href: url, external: false };
  const m = /^([^#?]*)(#[^?]*)?(\?.*)?$/.exec(url);
  const target = m[1] || "";
  const hash = m[2] ? m[2].slice(1) : "";
  if (!target) return { href: url, external: false };

  // 站点页写法：docs/<slug>.html 或 <slug>.html 或 site:<slug>
  let siteSlug = null;
  const siteMatch = /^(?:site:|(?:\.\.\/)*(?:docs\/)?)([a-z0-9-]+)(?:\.html)?$/.exec(target);
  if (siteMatch && pageSlugs.has(siteMatch[1]) && (target.includes(".html") || target.startsWith("site:"))) {
    siteSlug = siteMatch[1];
  }
  if (siteSlug) return { href: pageHref(ctx.slug, siteSlug, hash), external: false };
  if (/^(?:\.\.\/)*demo\/?$/.test(target)) return { href: demoHref(ctx.slug), external: false };

  if (ctx.sourcePath) {
    const resolved = path.posix.normalize(path.posix.join(path.posix.dirname(ctx.sourcePath), target));
    const repoKey = resolved.replace(/^\.\//, "");
    const mapped = repolinks[repoKey] || repolinks[repoKey.replace(/\/$/, "")];
    if (mapped) return { href: pageHref(ctx.slug, mapped.slug, hash || mapped.hash || ""), external: false };
    // 指向仓库内其它公开文件/目录：改写为 GitHub 链接，不在站点打包其内容
    if (!repoKey.startsWith("..")) {
      const suffix = repoKey.endsWith("/") ? "/" : "";
      return { href: githubUrl(repoKey + suffix) + (hash ? "#" + hash : ""), external: true };
    }
  }
  return { href: url, external: false };
}

function renderInline(text, ctx) {
  const codeSpans = [];
  let s = String(text).replace(/`([^`]+)`/g, (_, code) => {
    codeSpans.push(code);
    return "\u0000" + (codeSpans.length - 1) + "\u0000";
  });
  s = escapeHtml(s);
  // 嵌套徽章 [![alt](img)](href)：外链图片受 CSP img-src 'self' 限制无法加载，降级为纯链接文本。
  s = s.replace(/\[!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g, (_, alt, imgUrl, _imgTitle, href) => {
    const imgLink = resolveLink(imgUrl, ctx);
    const target = resolveLink(href, ctx);
    const attrs = target.external ? ' rel="noopener noreferrer"' : "";
    const open = '<a href="' + escapeHtml(target.href) + '"' + attrs + ">";
    if (imgLink.external) return open + alt + "</a>";
    return open + '<img src="' + escapeHtml(imgLink.href) + '" alt="' + escapeHtml(alt) + '" loading="lazy"></a>';
  });
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g, (_, alt, url) => {
    const link = resolveLink(url, ctx);
    if (link.external) return escapeHtml(alt);
    return '<img src="' + escapeHtml(link.href) + '" alt="' + escapeHtml(alt) + '" loading="lazy">';
  });
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g, (_, label, url) => {
    const link = resolveLink(url, ctx);
    const attrs = link.external ? ' rel="noopener noreferrer"' : "";
    return '<a href="' + escapeHtml(link.href) + '"' + attrs + ">" + label + "</a>";
  });
  s = s.replace(/&lt;((?:https?:\/\/|mailto:)[^&\s]+)&gt;/g, (_, url) =>
    '<a href="' + escapeHtml(url) + '" rel="noopener noreferrer">' + escapeHtml(url) + "</a>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, "$1<em>$2</em>");
  s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  s = s.replace(/\u0000(\d+)\u0000/g, (_, n) => "<code>" + escapeHtml(codeSpans[Number(n)]) + "</code>");
  return s;
}

function splitRow(line) {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  const cells = [];
  let current = "";
  for (let i = 0; i < trimmed.length; i++) {
    const ch = trimmed[i];
    if (ch === "\\" && trimmed[i + 1] === "|") { current += "|"; i++; continue; }
    if (ch === "|") { cells.push(current.trim()); current = ""; continue; }
    current += ch;
  }
  cells.push(current.trim());
  return cells;
}

function renderMarkdown(md, ctx) {
  const lines = String(md).replace(/\r\n?/g, "\n").split("\n");
  const html = [];
  const headings = [];
  const usedIds = ctx.usedIds;
  let i = 0;
  while (i < lines.length && lines[i].trim() === "") i++;
  let h1 = null;
  if (i < lines.length && /^#\s+/.test(lines[i])) {
    h1 = lines[i].replace(/^#\s+/, "").trim();
    i++;
  }
  const inlineCtx = { slug: ctx.slug, sourcePath: ctx.sourcePath };

  const pushHeading = (level, raw) => {
    const text = raw.trim();
    const id = uniqueId(slugify(text.replace(/`/g, "")), usedIds);
    const clamped = Math.max(2, Math.min(6, level + (ctx.demote || 0)));
    html.push(
      "<h" + clamped + ' id="' + id + '">' + renderInline(text, inlineCtx) +
      '<a class="anchor" href="#' + id + '" aria-hidden="true" tabindex="-1">#</a></h' + clamped + ">"
    );
    if (clamped <= 3) headings.push({ id, text: text.replace(/`/g, ""), level: clamped });
  };

  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*$/.test(line)) { i++; continue; }

    const fence = /^\s*```(.*)$/.exec(line);
    if (fence) {
      const lang = fence[1].trim().split(/\s+/)[0] || "";
      const body = [];
      i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { body.push(lines[i]); i++; }
      i++;
      html.push(
        "<pre><code" + (lang ? ' class="language-' + escapeHtml(lang) + '"' : "") + ">" +
        escapeHtml(body.join("\n")) + "</code></pre>"
      );
      continue;
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      pushHeading(heading[1].length, heading[2]);
      i++;
      continue;
    }

    if (/^(?:---|\*\*\*|___)\s*$/.test(line)) { html.push("<hr>"); i++; continue; }

    // 表格：表头 + 分隔行
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const header = splitRow(line);
      const sep = splitRow(lines[i + 1]);
      const align = sep.map((cell) => {
        const left = cell.startsWith(":");
        const right = cell.endsWith(":");
        if (left && right) return "center";
        if (right) return "right";
        if (left) return "left";
        return null;
      });
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && !/^\s*$/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
      const table = ['<div class="table-wrap"><table><thead><tr>'];
      header.forEach((cell, idx) => {
        const style = align[idx] ? ' style="text-align:' + align[idx] + '"' : "";
        table.push("<th" + style + ">" + renderInline(cell, inlineCtx) + "</th>");
      });
      table.push("</tr></thead><tbody>");
      rows.forEach((row) => {
        table.push("<tr>");
        header.forEach((_, idx) => {
          const style = align[idx] ? ' style="text-align:' + align[idx] + '"' : "";
          table.push("<td" + style + ">" + renderInline(row[idx] || "", inlineCtx) + "</td>");
        });
        table.push("</tr>");
      });
      table.push("</tbody></table></div>");
      html.push(table.join(""));
      continue;
    }

    if (/^\s*>/.test(line)) {
      const body = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { body.push(lines[i].replace(/^\s*>\s?/, "")); i++; }
      html.push("<blockquote><p>" + body.map((b) => renderInline(b, inlineCtx)).join("<br>") + "</p></blockquote>");
      continue;
    }

    if (/^\s*(?:[-*+]|\d+\.)\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i])) {
        const itemMatch = /^(\s*)([-*+]|\d+\.)\s+(.*)$/.exec(lines[i]);
        const indent = itemMatch[1].length;
        const ordered = /\d/.test(itemMatch[2]);
        const textParts = [itemMatch[3]];
        i++;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i])) {
          textParts.push(lines[i].trim());
          i++;
        }
        items.push({ indent, ordered, text: textParts.join(" ") });
      }
      let out = "";
      const stack = [];
      items.forEach((item) => {
        const level = item.indent >= 2 ? 1 : 0;
        const tag = item.ordered ? "ol" : "ul";
        while (stack.length > level + 1) { out += "</li></" + stack.pop() + ">"; }
        if (stack.length === level + 1 && stack[level] !== tag) {
          out += "</li></" + stack.pop() + ">";
        }
        if (stack.length === level) {
          out += "<" + tag + ">";
          stack.push(tag);
          out += "<li>" + renderInline(item.text, inlineCtx);
        } else {
          out += "</li><li>" + renderInline(item.text, inlineCtx);
        }
      });
      while (stack.length) out += "</li></" + stack.pop() + ">";
      html.push(out);
      continue;
    }

    // 段落
    const para = [line];
    i++;
    while (i < lines.length && !/^\s*$/.test(lines[i]) &&
      !/^(#{1,6})\s+/.test(lines[i]) && !/^\s*```/.test(lines[i]) &&
      !/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i]) && !/^\s*>/.test(lines[i]) &&
      !/^(?:---|\*\*\*|___)\s*$/.test(lines[i])) {
      para.push(lines[i]);
      i++;
    }
    html.push("<p>" + renderInline(para.join("\n").trim(), inlineCtx) + "</p>");
  }
  return { h1, html: html.join("\n"), headings };
}

async function readMaybe(file) {
  try {
    await access(path.join(root, file), FS.R_OK);
    return await readFile(path.join(root, file), "utf8");
  } catch {
    return null;
  }
}

function htmlToText(html) {
  return html
    .replace(/<pre><code[^>]*>([\s\S]*?)<\/code><\/pre>/g, (_, code) => " " + code + " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();
}

const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'";

function renderNav(currentSlug, prefix) {
  const parts = [];
  for (const group of groups) {
    const items = pages.filter((p) => p.group === group.id);
    if (!items.length) continue;
    parts.push('<h2>' + escapeHtml(group.label) + "</h2><ul>");
    for (const page of items) {
      const current = page.slug === currentSlug ? ' aria-current="page"' : "";
      const href = page.slug === currentSlug
        ? (currentSlug === "index" ? "index.html" : page.slug + ".html")
        : pageHref(currentSlug, page.slug, "");
      parts.push('<li><a href="' + escapeHtml(href) + '"' + current + ">" + escapeHtml(page.title) + "</a></li>");
    }
    parts.push("</ul>");
  }
  return parts.join("\n");
}

function renderPage(page, body, toc, hero, prefix) {
  const lang = page.lang || site.lang;
  const homeHref = pageHref(page.slug, "index", "") || "index.html";
  const title = page.slug === "index" ? site.name : page.title + " · " + site.name;
  const tocHtml = toc.length >= 2
    ? '<nav class="toc" aria-label="本页目录"><h2>本页目录</h2><ul>' +
      toc.map((h) => '<li class="toc-l' + h.level + '"><a href="#' + h.id + '">' + escapeHtml(h.text) + "</a></li>").join("") +
      "</ul></nav>"
    : "";
  const footerLinks = [
    ['<a href="' + escapeHtml(pageHref(page.slug, "quickstart", "")) + '">快速开始</a>'],
    ['<a href="' + escapeHtml(pageHref(page.slug, "overview", "")) + '">项目概览</a>'],
    ['<a href="' + escapeHtml(demoHref(page.slug)) + '">在线演示</a>'],
    ['<a href="https://github.com/' + repo.owner + "/" + repo.name + '" rel="noopener noreferrer">GitHub 仓库</a>'],
    ['<a href="https://github.com/' + repo.owner + "/" + repo.name + '/blob/' + repo.branch + '/LICENSE" rel="noopener noreferrer">MIT License</a>'],
  ].join("");
  return `<!doctype html>
<html lang="${escapeHtml(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="light dark">
<title>${escapeHtml(title)}</title>
<meta name="description" content="${escapeHtml(page.description || site.description)}">
<link rel="icon" href="${prefix}assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="${prefix}assets/site.css">
</head>
<body>
<a class="skip-link" href="#main">跳到正文</a>
<header class="site-header">
  <button class="nav-toggle" type="button" data-nav-toggle aria-expanded="false" aria-controls="site-sidebar">菜单</button>
  <a class="brand" href="${escapeHtml(homeHref)}"><img src="${prefix}assets/rdtools-mark.svg" alt="" width="28" height="28"><span>RDTools</span></a>
  <div class="search" role="search">
    <label class="visually-hidden" for="site-search">站内检索</label>
    <input id="site-search" type="search" placeholder="检索文档…（按 / 聚焦）" autocomplete="off" data-search-input data-index="${prefix}search-index.json" data-root="${prefix}">
    <div class="search-results" data-search-results hidden></div>
  </div>
  <button class="theme-toggle" type="button" data-theme-toggle aria-label="切换浅色/深色">◐</button>
</header>
<div class="layout">
  <nav id="site-sidebar" class="sidebar" aria-label="文档导航">
${renderNav(page.slug, prefix)}
  </nav>
  <main id="main" class="content" tabindex="-1">
${hero}
${tocHtml}
${body}
<footer class="page-footer">
  <nav aria-label="页脚链接">${footerLinks}</nav>
  <p>RDTools 文档门户 · 纯静态页面，无外部脚本与跟踪代码。</p>
</footer>
  </main>
</div>
<script src="${prefix}assets/site.js" defer></script>
<script src="${prefix}assets/search.js" defer></script>
</body>
</html>
`;
}

function render404() {
  const base = site.base;
  const links = pages
    .filter((p) => p.slug !== "index")
    .slice(0, 8)
    .map((p) => '<li><a href="' + base + "docs/" + p.slug + '.html">' + escapeHtml(p.title) + "</a></li>")
    .join("");
  return `<!doctype html>
<html lang="${escapeHtml(site.lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="light dark">
<title>页面未找到 · ${escapeHtml(site.name)}</title>
<link rel="icon" href="${base}assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="${base}assets/site.css">
</head>
<body>
<main id="main" class="content" tabindex="-1">
<h1>页面未找到</h1>
<p>请求的地址不存在。你可以返回 <a href="${base}">文档首页</a>，或从下列入口继续浏览：</p>
<ul>${links}<li><a href="${base}demo/">在线演示</a></li></ul>
</main>
</body>
</html>
`;
}

async function build(outDir) {
  await rm(outDir, { recursive: true, force: true });
  await mkdir(path.join(outDir, "docs"), { recursive: true });
  await mkdir(path.join(outDir, "assets"), { recursive: true });
  await cp(assetsDir, path.join(outDir, "assets"), { recursive: true });

  const index = { site: site.name, generatedFrom: repo.owner + "/" + repo.name, pages: [] };
  const manifest = { pages: [], assets: [], csp: CSP, base: site.base };

  for (const page of pages) {
    const usedIds = new Set();
    const blocks = [];
    const headings = [];
    let fallbackUsed = false;
    let demote = page.sections.length > 1;

    for (const section of page.sections) {
      let file = section.file;
      let md = await readMaybe(file);
      if (md === null && section.fallback) {
        file = section.fallback;
        md = await readMaybe(file);
        fallbackUsed = true;
      }
      if (md === null) throw new Error("missing source for page " + page.slug + ": " + section.file);
      const isRepoDoc = !file.startsWith("docs/site/pages/");
      const ctx = { slug: page.slug, sourcePath: isRepoDoc ? file : null, demote: page.sections.length > 1 ? 1 : 0, usedIds };
      const rendered = renderMarkdown(md, ctx);
      if (section.heading) {
        const id = uniqueId(section.anchor || slugify(section.heading), usedIds);
        blocks.push('<h2 id="' + id + '">' + escapeHtml(section.heading) + '<a class="anchor" href="#' + id + '" aria-hidden="true" tabindex="-1">#</a></h2>');
        headings.push({ id, text: section.heading, level: 2 });
      }
      blocks.push(rendered.html);
      headings.push(...rendered.headings);
    }

    let hero = "";
    if (page.hero) {
      hero = '<section class="hero" aria-labelledby="hero-title">' +
        (page.hero.eyebrow ? '<p class="hero-eyebrow">' + escapeHtml(page.hero.eyebrow) + "</p>" : "") +
        '<h1 class="hero-title" id="hero-title">' + escapeHtml(page.hero.title) + "</h1>" +
        (page.hero.lead ? '<p class="hero-lead">' + escapeHtml(page.hero.lead) + "</p>" : "") +
        (page.ctas && page.ctas.length
          ? '<div class="hero-ctas">' + page.ctas.map((cta) => {
              const resolved = resolveLink(cta.href, { slug: page.slug, sourcePath: null });
              const cls = cta.primary ? "btn btn-primary" : "btn";
              return '<a class="' + cls + '" href="' + escapeHtml(resolved.href) + '">' + escapeHtml(cta.label) + "</a>";
            }).join("") + "</div>"
          : "") +
        "</section>";
    } else {
      const h1Title = page.slug === "index" ? site.name : page.title;
      hero = '<h1 class="page-title">' + escapeHtml(h1Title) + "</h1>";
    }

    const body = blocks.join("\n");
    const prefix = page.slug === "index" ? "" : "../";
    const html = renderPage(page, body, headings, hero, prefix);
    const rel = page.slug === "index" ? "index.html" : "docs/" + page.slug + ".html";
    await writeFile(path.join(outDir, rel), html, "utf8");
    manifest.pages.push({ slug: page.slug, file: rel, title: page.title, headings: headings.map((h) => h.id) });
    index.pages.push({
      slug: page.slug,
      title: page.title,
      headings: headings.map((h) => ({ id: h.id, text: h.text })),
      text: htmlToText(body + " " + (page.description || "")),
    });
    if (fallbackUsed) manifest.fallbackUsed = (manifest.fallbackUsed || []).concat(page.slug);
  }

  manifest.assets = ["assets/site.css", "assets/site.js", "assets/search.js", "assets/rdtools-mark.svg", "assets/favicon.svg", "search-index.json", "404.html"];
  await writeFile(path.join(outDir, "search-index.json"), JSON.stringify(index), "utf8");
  await writeFile(path.join(outDir, "404.html"), render404(), "utf8");
  await writeFile(path.join(outDir, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n", "utf8");
  await writeFile(path.join(outDir, ".nojekyll"), "", "utf8");
  return manifest;
}

async function copyInto(fromDir, toDir) {
  await mkdir(toDir, { recursive: true });
  await cp(fromDir, toDir, { recursive: true });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const manifest = await build(args.out);
  const summary = { out: args.out, pages: manifest.pages.length, fallbackUsed: manifest.fallbackUsed || [] };
  if (args.stitch) {
    // 拼装目标是构建产物目录：仅允许名为 dist-demo 或位于系统临时目录下的路径，避免误删源码。
    const base = path.basename(args.stitch);
    const inTmp = args.stitch.startsWith(path.resolve(os.tmpdir()) + path.sep);
    if (base !== "dist-demo" && !inTmp) {
      throw new Error("refusing to clean stitch target " + args.stitch + " (basename must be dist-demo or path under tmp)");
    }
    await rm(args.stitch, { recursive: true, force: true });
    await mkdir(args.stitch, { recursive: true });
    await copyInto(args.out, args.stitch);
    await writeFile(path.join(args.stitch, ".gitignore"), "*\n", "utf8");
    summary.stitch = args.stitch;
    if (args.demoApp) {
      const demoOut = path.join(args.stitch, "demo");
      await rm(demoOut, { recursive: true, force: true });
      await copyInto(args.demoApp, demoOut);
      summary.demoApp = demoOut;
    }
  }
  process.stdout.write(JSON.stringify(summary, null, 2) + "\n");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    process.stderr.write("build-oss-site failed: " + (error && error.stack ? error.stack : error) + "\n");
    process.exitCode = 1;
  });
}

export { build, renderMarkdown, resolveLink, parseArgs, slugify };
