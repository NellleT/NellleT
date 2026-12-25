<script setup>
defineProps({ name: { type: String, required: true }, size: { type: Number, default: 20 } })
const paths = {
  play: 'M6 4.5v11l9-5.5z',
  pause: 'M7 4.5v11M13 4.5v11',
  check: 'M4 10.5l4 4 8-9',
  warn: 'M10 3.5L18 16.5H2zM10 8.5v3.5M10 14.2v.1',
  stop: 'M5 5l10 10M15 5L5 15',
  trash: 'M4 6h12M8 6V4h4v2M6 6l.7 10h6.6L14 6',
  save: 'M10 3v9M6.5 8.5L10 12l3.5-3.5M4 16h12',
  copy: 'M7 7h9v9H7zM4 13V4h9',
  plus: 'M10 4v12M4 10h12',
  knife: 'M3 16l3.5-6.5L15 3.5l1.5 1.5-7 8.5L3 16zM8.5 8l3 3',
  gear: 'M10 7.2a2.8 2.8 0 100 5.6 2.8 2.8 0 000-5.6zM10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M15.3 4.7l-1.4 1.4M6.1 13.9l-1.4 1.4',
  out: 'M8 5H4v11h11v-4M11 4h5v5M16 4l-7 7',
  sound: 'M4 8v4h3l4 3.5v-11L7 8zM14 7.5a4 4 0 010 5',
  mute: 'M4 8v4h3l4 3.5v-11L7 8zM14 8l4 4M18 8l-4 4',
  again: 'M15.5 8A6 6 0 104.6 13M15.8 4v4.2h-4.2',
}
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"
       stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <path :d="paths[name]" :fill="name === 'play' ? 'currentColor' : 'none'" />
  </svg>
</template>
