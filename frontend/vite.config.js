import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(path.dirname(fileURLToPath(import.meta.url)), './src'),
    },
  },
  esbuild: { jsx: 'automatic' },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    // Give jsdom a non-opaque origin so browser storage is available under
    // Node's test runner as it is in the real application.
    environmentOptions: {
      jsdom: { url: 'http://localhost/' },
    },
    globals: true,
    setupFiles: './src/test/setup.js',
    css: true,
    coverage: {
      provider: 'v8',
      // Focus coverage on the typed shared-infrastructure layer (utils, hooks,
      // API client); pages remain untyped .jsx and are migrated in later batches.
      include: ['src/utils/**', 'src/hooks/**', 'src/api/client.ts'],
      reporter: ['text', 'text-summary'],
    },
  },
});
