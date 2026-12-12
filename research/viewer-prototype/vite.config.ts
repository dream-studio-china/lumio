import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath, URL } from 'node:url'

/** GitHub Pages serves a project site under /<repo>/. Set BASE_PATH to match; local runs use /. */
const path = (process.env.BASE_PATH ?? '/').replace(/^\/+|\/+$/g, '')
const base = path ? `/${path}/` : '/'

export default defineConfig({
  base,
  plugins: [vue(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { port: 5180, strictPort: true },
  preview: { port: 4180, strictPort: true },
  test: { include: ['src/**/*.test.ts'], environment: 'node' },
})
