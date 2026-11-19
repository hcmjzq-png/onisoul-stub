<script setup lang="ts">
defineProps<{ name: string; size?: number }>()
const shapes: Record<string, string[]> = {
  arrow: ['M5 12h14', 'm13 6 6 6-6 6'],
  external: ['M15 3h6v6', 'm10 14 11-11', 'M21 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5'],
  grid: ['M3 3h7v7H3z', 'M14 3h7v7h-7z', 'M3 14h7v7H3z', 'M14 14h7v7h-7z'],
  users: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'],
  news: ['M4 3h16v18H4z', 'M8 7h8', 'M8 11h8', 'M8 15h4'],
  server: ['M3 3h18v7H3z', 'M3 14h18v7H3z', 'M7 6.5h.01', 'M7 17.5h.01'],
  shield: ['M12 3 3 7v5c0 5 9 9 9 9s9-4 9-9V7z', 'm8 12 3 3 5-6'],
  sword: ['m3 21 6-6', 'm3 14 7 7', 'm6 13 11-10h4v4L11 18'],
  map: ['m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z', 'M9 3v15', 'M15 6v15'],
  clock: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20', 'M12 6v6l4 2'],
  refresh: ['M20 7v5h-5', 'M4 17v-5h5', 'M6.1 6.1A8 8 0 0 1 19.5 9', 'M17.9 17.9A8 8 0 0 1 4.5 15'],
  plus: ['M12 5v14', 'M5 12h14'],
  search: ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16', 'm17 17 4 4'],
  close: ['m6 6 12 12', 'M18 6 6 18'],
  edit: ['m16 3 5 5-13 13H3v-5z', 'm13 6 5 5'],
  logout: ['M9 3H4v18h5', 'M9 12h12', 'm16 7 5 5-5 5'],
  lock: ['M5 10h14v11H5z', 'M8 10V7a4 4 0 0 1 8 0v3'],
  check: ['m5 12 4 4L19 6'],
  download: ['M12 3v12', 'm7 10 5 5 5-5', 'M5 17v4h14v-4'],
  info: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20', 'M12 11v6', 'M12 7h.01'],
  menu: ['M4 6h16', 'M4 12h16', 'M4 18h16'],
}
</script>
<template><svg :width="size || 20" :height="size || 20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(shape, index) in (shapes[name] || shapes.info)" :key="index" :d="shape" /></svg></template>
