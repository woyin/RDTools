import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import process from 'node:process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const backendPort = process.env.E2E_BACKEND_PORT || '8000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(path.dirname(fileURLToPath(import.meta.url)), './src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: `http://localhost:${backendPort}`,
        changeOrigin: true,
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (
            id.includes('node_modules/react/') ||
            id.includes('node_modules/react-dom/') ||
            id.includes('node_modules/react-router/') ||
            id.includes('node_modules/react-router-dom/')
          ) {
            return 'vendor-react';
          }
          // recharts must stay out of manualChunks: only the chart pages import it,
          // and a shared chunk here also becomes a static import of vendor-react.
          if (id.includes('node_modules/lucide-react/')) {
            return 'vendor-icons';
          }
        },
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
    include: ['src/**/*.{test,spec}.{js,jsx,ts,tsx}'],
    setupFiles: './src/test/setup.ts',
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
