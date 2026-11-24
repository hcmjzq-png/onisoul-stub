import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: { proxy: { '/portal-api': 'http://127.0.0.1:18100' } },
  build: { sourcemap: false },
})
