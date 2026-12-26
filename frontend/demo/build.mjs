#!/usr/bin/env node
/**
 * 公开演示站点构建脚本（OSS08）。
 * 用法：node frontend/demo/build.mjs
 * 产物：frontend/dist-demo/（已 gitignore，不入库）
 * 依赖：frontend/node_modules 中已安装的 vite / react / tailwindcss（本脚本不联网安装）。
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const demoDir = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(demoDir, '..');
const outDir = process.env.DEMO_OUT ? path.resolve(process.env.DEMO_OUT) : path.resolve(frontendDir, 'dist-demo');
const viteBin = path.resolve(frontendDir, 'node_modules/vite/bin/vite.js');

if (!fs.existsSync(viteBin)) {
  console.error('[demo-build] 缺少依赖：请先在 frontend/ 执行 npm ci（本脚本不会自动联网安装）。');
  process.exit(2);
}

const result = spawnSync(
  process.execPath,
  [viteBin, 'build', '--config', path.resolve(demoDir, 'vite.config.js')],
  { cwd: demoDir, stdio: 'inherit', env: process.env },
);
if (result.status !== 0) {
  process.exit(result.status ?? 1);
}

const indexHtml = path.join(outDir, 'index.html');
if (!fs.existsSync(indexHtml)) {
  console.error('[demo-build] 构建完成但缺少 dist-demo/index.html');
  process.exit(1);
}
// 演示使用 HashRouter；仍复制 404.html 作为 Pages 子路径深链兜底。
fs.copyFileSync(indexHtml, path.join(outDir, '404.html'));
// 产物不入库：在输出目录内放置忽略规则，避免 dist-demo 被误加入版本控制。
fs.writeFileSync(path.join(outDir, '.gitignore'), '*\n');
const assetsDir = path.join(outDir, 'assets');
const assets = fs.existsSync(assetsDir) ? fs.readdirSync(assetsDir) : [];
const totalBytes = assets.reduce((sum, name) => sum + fs.statSync(path.join(assetsDir, name)).size, 0);
console.log('[demo-build] dist-demo 构建完成：assets ' + assets.length + ' 个，共 ' + (totalBytes / 1024).toFixed(1) + ' KB');
