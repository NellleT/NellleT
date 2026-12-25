<script setup>
import { ref } from 'vue'
import { api } from '../api.js'
import { attempt } from '../store.js'

const emit = defineEmits(['added'])
const url = ref('')
const streamer = ref('')
const video = ref(null)
const chat = ref(null)
const busy = ref(false)

async function send(action) {
  busy.value = true
  const made = await attempt(action, 'Эфир на столе, разбираю')
  busy.value = false
  if (made) emit('added', made.id)
}
const byLink = () => send(() => api.post('/streams', { url: url.value.trim() }))
function byFile() {
  const form = new FormData()
  form.append('video', video.value)
  form.append('streamer', streamer.value)
  if (chat.value) form.append('chat', chat.value)
  send(() => api.post('/streams/file', form))
}
</script>

<template>
  <div class="add">
    <form @submit.prevent="byLink">
      <label class="field"><span>Ссылка на запись эфира, Twitch или YouTube</span>
        <input v-model="url" type="url" required placeholder="https://www.twitch.tv/videos/…" /></label>
      <button class="btn main" :disabled="busy || !url">Разобрать</button>
    </form>
    <form @submit.prevent="byFile">
      <label class="field"><span>Или видео с диска</span><input type="file" accept="video/*,.mkv,.ts,.flv" required @change="video = $event.target.files[0]" /></label>
      <label class="field"><span>Кто стример</span><input v-model="streamer" maxlength="80" /></label>
      <label class="field"><span>Файл чата, если есть</span><input type="file" accept=".json,.jsonl,.txt" @change="chat = $event.target.files[0]" /></label>
      <button class="btn" :disabled="busy || !video">Загрузить и разобрать</button>
    </form>
  </div>
</template>

<style scoped>
.add { display: grid; grid-template-columns: 1fr 1.3fr; gap: 24px 48px; margin-top: 24px; padding-bottom: 8px; }
form { display: grid; gap: 14px; align-content: start; justify-items: start; }
form:last-child { grid-template-columns: 1fr 1fr; }
form:last-child .field:first-child { grid-column: 1 / -1; }
.field { width: 100%; }
.field > span { color: var(--on-mat-2); }
input { color: var(--ink); }
input[type='file'] { color: var(--on-mat); max-width: 100%; }
input::file-selector-button { min-height: 40px; margin-right: 12px; padding: 0 14px; border: 1.5px solid currentColor; background: none; color: inherit; font: inherit; }
@media (max-width: 860px) { .add, form:last-child { grid-template-columns: minmax(0, 1fr); } }
</style>
