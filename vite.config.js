import { resolve } from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({
  build: {
    rollupOptions: {
      input: {
        main: resolve(import.meta.dirname, 'index.html'),
        studio: resolve(import.meta.dirname, 'studio.html'),
        explainer: resolve(import.meta.dirname, 'explainer.html'),
        head: resolve(import.meta.dirname, 'head.html'),
      },
    },
  },
});
