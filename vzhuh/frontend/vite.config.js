import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const server = process.env.VZHUH_API ?? 'http://127.0.0.1:8080'

/** Витрине нужны своё имя и описание для поиска по страницам. */
const about = {
  name: 'about',
  transformIndexHtml: (html) => html.replace(/<title>.*<\/title>/, `<title>Вжух, нарезка стримов</title>
    <meta name="claude:search" content="Working demo of Vzhuh, a clip studio for Russian-speaking Twitch and YouTube streams, with invented streamers and numbers. A person goes through moments found on a paper tape of chat activity, edits a vertical clip with hook, subtitles and ad banner, plans TikTok and Shorts releases, and compares sponsor payouts. Teal cutting mat, white chart paper, yellow blade. Similar to Opus Clip or Eklipse." />`),
}

export default defineConfig(({ mode }) => ({
  // Режим page собирает витрину без сервера: данные лежат рядом с сайтом.
  base: './',
  plugins: [vue(), mode === 'page' && about],
  define: { __PAGE__: JSON.stringify(mode === 'page') },
  publicDir: mode === 'page' ? 'page-media' : 'public',
  build: { outDir: mode === 'page' ? 'dist-page' : 'dist', assetsInlineLimit: 0 },
  server: { proxy: Object.fromEntries(['/api', '/media', '/oauth'].map((path) => [path, server])) },
}))
