import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    proxy: {
      '/ask': 'http://127.0.0.1:8000',
      '/demo-status': 'http://127.0.0.1:8000',
      '/demo-session': 'http://127.0.0.1:8000',
    },
  },
});
