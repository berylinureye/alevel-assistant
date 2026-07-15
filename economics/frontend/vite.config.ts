import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig(() => {
  const configuredHost = process.env.ECONOMICS_DEV_HOST?.trim()
  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: configuredHost || '127.0.0.1',
      port: 3010,
      proxy: {
        '/api/v1/economics': {
          target: 'http://localhost:8000',
          timeout: 180_000,
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: './src/test/setup.ts',
      css: false,
    },
  }
})
