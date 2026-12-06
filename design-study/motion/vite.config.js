import path from 'node:path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The trial reads the world study next to it: its source files, and its public folder with the
// city parts and aerial photos (see ../world/README.md for how to fill it).
// WORLD_PUBLIC names another folder with the same content.
export default defineConfig({
  plugins: [react()],
  publicDir: process.env.WORLD_PUBLIC || path.resolve(import.meta.dirname, '../world/public'),
  server: { host: '127.0.0.1', port: Number(process.env.PORT) || 8824, strictPort: true, fs: { strict: false } },
  build: { chunkSizeWarningLimit: 4000 }
});
