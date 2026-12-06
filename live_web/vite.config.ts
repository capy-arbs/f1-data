import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

// In dev, /api goes to the Python live server (python -m live.server ...).
// base './': asset URLs are relative, so the same build works at the server
// root (tailnet) and under /live/ (public, embedded in Box-Box).
export default defineConfig({
  base: './',
  plugins: [svelte()],
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8502', changeOrigin: true } },
  },
})
