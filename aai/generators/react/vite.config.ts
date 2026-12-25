import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The built files go to where the back end finds them.
export default defineConfig({
  plugins: [react()],
  build: { outDir: '{{PUBLIC}}', assetsDir: 'assets', emptyOutDir: {{EMPTY}} },
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  test: { environment: 'jsdom', include: ['src/**/*.test.{ts,tsx}'] },
})
