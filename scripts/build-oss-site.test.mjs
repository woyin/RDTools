#!/usr/bin/env node
// OSS06 文档门户验收测试（node --test scripts/build-oss-site.test.mjs）
// 零依赖：先真实构建到临时目录，再对产物做确定性断言。
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, readdir, rm, mkdir, writeFile, stat } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const script = path.join(root, "scripts/build-oss-site.mjs");

let outDir;
let manifest;
let index;
const htmlFiles = new Map();

const EXTERNAL_OK = /^(?:https?:|mailto:|#)/;
const pages = ["index.html", ...[]];

async function walk(dir, base = "") {
  const entries = await readdir(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const rel = base ? base + "/" + entry.name : entry.name;
    if (entry.isDirectory()) files.push(...(await walk(path.join(dir, entry.name), rel)));
    else files.push(rel);
  }
  return files;
}

before(async () => {
  outDir = await mkdtemp(path.join(os.tmpdir(), "rdtools-oss-site-test-"));
  execFileSync(process.execPath, [script, "--out", outDir], { cwd: root, stdio: "pipe" });
  manifest = JSON.parse(await readFile(path.join(outDir, "manifest.json"), "utf8"));
  index = JSON.parse(await readFile(path.join(outDir, "search-index.json"), "utf8"));
  for (const file of await walk(outDir)) {
    if (file.endsWith(".html")) htmlFiles.set(file, await readFile(path.join(outDir, file), "utf8"));
  }
});

after(async () => {
  if (outDir) await rm(outDir, { recursive: true, force: true });
});

test("所有配置页面都已生成，且首页/404/索引/资源齐全", async () => {
  for (const page of manifest.pages) {
    assert.ok(htmlFiles.has(page.file), "missing page " + page.file);
  }
  assert.ok(htmlFiles.has("index.html"));
  assert.ok(htmlFiles.has("404.html"));
  const indexOk = await stat(path.join(outDir, "search-index.json")).then(() => true).catch(() => false);
  assert.ok(indexOk, "search-index.json missing");
  for (const asset of ["assets/site.css", "assets/site.js", "assets/search.js", "assets/rdtools-mark.svg", "assets/favicon.svg"]) {
    assert.ok(manifest.assets.includes(asset), "asset not listed " + asset);
  }
  assert.ok(htmlFiles.size >= 14, "expected >=14 html files, got " + htmlFiles.size);
});

test("无外部脚本、无跟踪代码，CSP 限制同源", () => {
  for (const [file, html] of htmlFiles) {
    assert.doesNotMatch(html, /<script[^>]+src=["']https?:/i, file + " loads external script");
    assert.doesNotMatch(html, /<link[^>]+href=["']https?:/i, file + " loads external stylesheet");
    assert.doesNotMatch(html, /google-analytics|googletagmanager|plausible|umami|matomo|fonts\.googleapis/i, file + " has tracking/external font");
    assert.doesNotMatch(html, /<iframe/i, file + " has iframe");
    assert.match(html, /http-equiv="Content-Security-Policy"/, file + " missing CSP");
    assert.match(html, /default-src 'self'; script-src 'self'; style-src 'self'/, file + " CSP not same-origin");
    assert.match(html, /name="viewport"/, file + " missing viewport");
    assert.match(html, /<meta name="referrer" content="no-referrer">/, file + " missing referrer policy");
  }
});

test("所有站内链接与锚点可解析（相对链接，无 404）", async () => {
  const ids = new Map();
  for (const [file, html] of htmlFiles) {
    const set = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
    ids.set(file, set);
  }
  const problems = [];
  for (const [file, html] of htmlFiles) {
    for (const m of html.matchAll(/\s(?:href|src)="([^"]+)"/g)) {
      const url = m[1].replace(/&amp;/g, "&");
      if (EXTERNAL_OK.test(url)) {
        if (url.startsWith("#")) {
          const id = url.slice(1);
          if (id && !ids.get(file).has(id)) problems.push(file + ": missing anchor " + url);
        }
        continue;
      }
      const [rawPath, hash] = url.split("#");
      let targetPath;
      if (rawPath.startsWith("/")) {
        // 仅 404.html 使用站点根绝对路径（任意深度的 404 无法用相对路径解析）
        if (file !== "404.html") { problems.push(file + ": root-absolute link outside 404: " + url); continue; }
        if (!rawPath.startsWith("/RDTools/")) { problems.push(file + ": unexpected base in " + url); continue; }
        targetPath = rawPath.slice("/RDTools/".length) || "index.html";
      } else {
        targetPath = path.posix.normalize(path.posix.join(path.posix.dirname(file), rawPath));
      }
      let target = targetPath;
      if (targetPath.endsWith("/")) target = path.posix.join(targetPath, "index.html");
      if (target === "404.html") continue;
      if (target.startsWith("demo/")) continue; // 演示产物由 Pages 集成步骤拼入
      if (!htmlFiles.has(target)) {
        let exists = false;
        try { await stat(path.join(outDir, target)); exists = true; } catch { exists = false; }
        if (!exists) problems.push(file + ": broken link " + url);
        continue;
      }
      if (hash && htmlFiles.has(target) && !ids.get(target).has(hash)) {
        problems.push(file + ": missing anchor " + url);
      }
    }
  }
  assert.deepEqual(problems, []);
});

test("未渲染的 Markdown 语法残留为 0", () => {
  const leftovers = [];
  for (const [file, html] of htmlFiles) {
    const body = html.replace(/<pre>[\s\S]*?<\/pre>/g, "").replace(/<code>[\s\S]*?<\/code>/g, "");
    if (/\]\([^)]+\.md\)/.test(body)) leftovers.push(file + ": raw md link");
    if (/^#{2,6} /m.test(body)) leftovers.push(file + ": raw heading");
    if (/\*\*[^*]+\*\*/.test(body)) leftovers.push(file + ": raw bold");
  }
  assert.deepEqual(leftovers, []);
});

test("徽章与长路径渲染：嵌套徽章降级为链接文本，无字面 Markdown 残留", async () => {
  for (const file of ["docs/overview.html", "docs/en.html"]) {
    const html = htmlFiles.get(file);
    assert.ok(!html.includes("[[CI]]"), file + ": raw badge left");
    assert.ok(!/\]\(https?:/.test(html), file + ": raw markdown link text");
    assert.match(html, /<a href="https:\/\/github\.com\/woyin\/RDTools\/actions\/workflows\/ci\.yml" rel="noopener noreferrer">CI<\/a>/, file + ": CI badge link missing");
    assert.match(html, /<a href="https:\/\/github\.com\/woyin\/RDTools\/blob\/master\/LICENSE" rel="noopener noreferrer">License: MIT<\/a>/, file + ": license badge link missing");
  }
  const css = await readFile(path.join(outDir, "assets/site.css"), "utf8");
  assert.match(css, /\.content[^{]*\{[^}]*overflow-wrap:\s*anywhere/, "content must allow long paths to wrap");
  assert.match(css, /\.content a[^{]*\{[^}]*overflow-wrap:\s*anywhere/, "content links must allow long paths to wrap");
});

test("语义化结构与导航：header/nav/main/footer、aria-current、语言声明", () => {
  for (const [file, html] of htmlFiles) {
    if (file === "404.html") continue;
    assert.match(html, /<header class="site-header">/, file + " missing header");
    assert.match(html, /<nav id="site-sidebar" class="sidebar" aria-label="文档导航">/, file + " missing nav");
    assert.match(html, /<main id="main"/, file + " missing main");
    assert.match(html, /<footer class="page-footer">/, file + " missing footer");
    assert.match(html, /aria-current="page"/, file + " missing aria-current");
    assert.match(html, /<html lang="(zh-CN|en)">/, file + " missing lang");
  }
  const en = htmlFiles.get("docs/en.html");
  assert.match(en, /<html lang="en">/, "English entry must declare lang=en");
  assert.match(en, /demo\//, "English entry must link the demo");
});

test("中文优先与必需入口：快速开始、关键流程、部署、治理、安全、英文、演示", () => {
  const home = htmlFiles.get("index.html");
  for (const target of ["docs/quickstart.html", "docs/flows.html", "docs/deploy.html", "docs/governance.html", "docs/security.html", "docs/en.html", "demo/"]) {
    assert.ok(home.includes('href="' + target + '"'), "home missing link " + target);
  }
  const quickstart = htmlFiles.get("docs/quickstart.html");
  assert.ok(quickstart.includes("scripts/quickstart.sh"), "quickstart must show the one-line command");
  const flows = htmlFiles.get("docs/flows.html");
  assert.ok(flows.includes("docs/quickstart.html") || flows.includes("quickstart.html"), "flows must link quickstart");
  const slugs = manifest.pages.map((p) => p.slug);
  for (const slug of ["quickstart", "flows", "deploy", "governance", "security", "en", "demo"]) {
    assert.ok(slugs.includes(slug), "missing page " + slug);
  }
  assert.match(home, /<html lang="zh-CN">/);
  assert.match(home, /class="hero"/);
  assert.match(home, /<h1 class="hero-title"/);
});

test("站内检索索引覆盖所有页面且文本非空", () => {
  assert.equal(index.pages.length, manifest.pages.length);
  for (const entry of index.pages) {
    assert.ok(entry.slug && entry.title, "index entry incomplete");
    assert.ok(entry.text.length > 40, "index text too short for " + entry.slug);
    assert.ok(Array.isArray(entry.headings) && entry.headings.length > 0, "no headings for " + entry.slug);
  }
  const ci = index.pages.find((p) => p.slug === "ci");
  assert.ok(ci.text.includes("CI"), "index text does not include page content");
});

test("响应式样式：媒体查询、网格布局、深浅色变量", async () => {
  const css = await readFile(path.join(outDir, "assets/site.css"), "utf8");
  assert.match(css, /@media \(max-width: 960px\)/);
  assert.match(css, /grid-template-columns/);
  assert.match(css, /prefers-color-scheme: dark/);
  assert.match(css, /clamp\(/);
  assert.doesNotMatch(css, /@import\s+url\(["']?https?:/);
  assert.doesNotMatch(css, /fonts\.googleapis|cdn\./);
});

test("公开内容边界：仅收录公开文档，无内部计划目录与隐私/密钥", async () => {
  // 公开文档中的示例路径 unix:///Users/<you>/... 与测试样例 unix:///Users/example/... 为良性占位符
  const all = ([...htmlFiles.entries()].map(([f, h]) => f + "\n" + h).join("\n") + JSON.stringify(index))
    .replace(/unix:\/\/\/Users\/(?:&lt;you&gt;|&lt;user&gt;|<you>|example)\//g, "unix://EXAMPLE/");
  for (const forbidden of ["/Users/", "breestealth", "@gmail", "@qq.com", "@163.com", "sk-", "quickstart.env"]) {
    if (forbidden === "quickstart.env") {
      // 文档仅说明凭据文件位置与“勿提交入库”，不得出现实际凭据值
      assert.doesNotMatch(all, /QUICKSTART_ADMIN_PASSWORD=[^\s<]/);
      continue;
    }
    assert.ok(!all.includes(forbidden), "leaked forbidden string: " + forbidden);
  }
  // 内部计划/归档/验收目录不得生成站点页面（正文若提及只作为 GitHub 链接，不打包内容）
  const files = await walk(outDir);
  for (const internal of ["plans", "archive", "verification", "ops"]) {
    assert.ok(!files.some((f) => f.includes("/" + internal + "/")), "internal directory packaged: " + internal);
    assert.ok(!manifest.pages.some((pg) => pg.slug === internal || pg.slug.startsWith(internal + "-")), "internal page generated: " + internal);
  }
  assert.ok(!/authorization:\s*bearer/i.test(all));
});

test("拼装模式：--stitch 与 --demo-app 生成站点根 + demo 子路径", async () => {
  const tmp = await mkdtemp(path.join(os.tmpdir(), "rdtools-oss-stitch-"));
  const dist = path.join(tmp, "dist-demo");
  const app = path.join(tmp, "demo-app");
  await mkdir(app, { recursive: true });
  await writeFile(path.join(app, "index.html"), "<!doctype html><title>demo</title>", "utf8");
  execFileSync(process.execPath, [script, "--out", path.join(tmp, "site"), "--stitch", dist, "--demo-app", app], { cwd: root, stdio: "pipe" });
  const stitched = [
    "index.html", "404.html", "search-index.json", "docs/quickstart.html", "docs/en.html",
    "assets/site.css", "assets/search.js", "assets/rdtools-mark.svg", "demo/index.html",
  ];
  for (const rel of stitched) {
    const ok = await stat(path.join(dist, rel)).then(() => true).catch(() => false);
    assert.ok(ok, "stitch missing " + rel);
  }
  const home = await readFile(path.join(dist, "index.html"), "utf8");
  assert.ok(home.includes('href="demo/"'), "stitched home must link demo/");
  await rm(tmp, { recursive: true, force: true });
});
