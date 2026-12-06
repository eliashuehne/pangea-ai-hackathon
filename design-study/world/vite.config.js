import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 8821, strictPort: true },
  build: { chunkSizeWarningLimit: 2500 }
});
