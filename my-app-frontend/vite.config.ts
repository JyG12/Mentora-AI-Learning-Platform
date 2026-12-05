import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // BACKEND_URL picks the backend /api/* is forwarded to, the same way
  // server.js does in production. Set it in .env.local (gitignored) to develop
  // against the deployed backend instead of a local one, e.g.
  //   BACKEND_URL=https://my-app-backend-yjom.onrender.com
  const env = { ...loadEnv(mode, process.cwd(), ''), ...process.env }
  const backend = env.BACKEND_URL || 'http://localhost:8000'

  return {
    plugins: [react()],
    server: {
      proxy: {
        // Forward /api/* to the backend so the browser avoids CORS in dev
        '/api': { target: backend, changeOrigin: true },
      },
    },
  }
})
