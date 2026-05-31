import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          sigma: ['sigma', 'graphology', '@react-sigma/core', 'graphology-layout-forceatlas2'],
          vendor: ['react', 'react-dom', 'react-router-dom', 'axios', 'react-markdown'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:9000',
      '/ws': {
        target: 'ws://localhost:9000',
        ws: true,
      },
    },
  },
})
