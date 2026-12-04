import { resolve } from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({
  build: {
    rollupOptions: {
      input: {
        main: resolve(import.meta.dirname, 'index.html'),
        explainer: resolve(import.meta.dirname, 'explainer.html'),
      },
    },
  },
});
