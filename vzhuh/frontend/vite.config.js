import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const server = process.env.VZHUH_API ?? 'http://127.0.0.1:8080'

export default defineConfig(({ mode }) => ({
  // Режим page собирает витрину без сервера: данные лежат рядом с сайтом.
  base: './',
  plugins: [vue()],
  define: { __PAGE__: JSON.stringify(mode === 'page') },
  publicDir: mode === 'page' ? 'page-media' : 'public',
  build: { outDir: mode === 'page' ? 'dist-page' : 'dist', assetsInlineLimit: 0 },
  server: { proxy: Object.fromEntries(['/api', '/media', '/oauth'].map((path) => [path, server])) },
}))
