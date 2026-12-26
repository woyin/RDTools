import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

// 独立的演示站点构建配置：不修改生产入口 vite.config.js / index.html / package.json。
const demoDir = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(demoDir, '..');

export default defineConfig({
  root: demoDir,
  base: process.env.DEMO_BASE || '/RDTools/demo/',
  publicDir: path.resolve(demoDir, 'public'),
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(frontendDir, 'src'),
    },
  },
  build: {
    // 默认输出 frontend/dist-demo/；可用 DEMO_OUT 指定临时目录（例如与文档站拼接前的独立构建）。
    outDir: process.env.DEMO_OUT ? path.resolve(process.env.DEMO_OUT) : path.resolve(frontendDir, 'dist-demo'),
    emptyOutDir: true,
    rollupOptions: {
      input: path.resolve(demoDir, 'index.html'),
    },
  },
  preview: {
    port: 4174,
    strictPort: false,
  },
});
