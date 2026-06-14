import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    globals: true,
    setupFiles: ['./src/renderer/test-setup.ts'],
    projects: [
      {
        test: {
          name: 'renderer',
          include: ['tests/renderer/**/*.test.ts', 'tests/renderer/**/*.test.tsx'],
          environment: 'jsdom',
          globals: true,
          setupFiles: ['./src/renderer/test-setup.ts'],
        },
        plugins: [react()],
      },
      {
        test: {
          name: 'main',
          include: ['tests/main/**/*.test.ts'],
          environment: 'node',
          globals: true,
        },
      },
    ],
  },
})
