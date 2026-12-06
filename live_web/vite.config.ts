import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

// In dev, /api goes to the Python live server (python -m live.server ...).
export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8502', changeOrigin: true } },
  },
})
