// Production server for the frontend (Render Web Service, runtime: node).
//
//   npm run build && npm start
//
// Serves the built pages from dist/ and proxies /api/* to the Flask backend so
// the browser only ever talks to this origin: no CORS, and the backend URL is
// configured once here (BACKEND_URL) instead of in every page.
//
// Add your own server-side routes below the proxy. Parse JSON per route
// (e.g. app.post('/something', express.json(), handler)) rather than globally:
// a global body parser would consume the request stream before the proxy
// forwards it and break every POST to /api/*.
import express from 'express'
import { createProxyMiddleware } from 'http-proxy-middleware'
import fs from 'node:fs'
import path from 'node:path'

const PORT = Number(process.env.PORT) || 3000
const BACKEND_URL = (process.env.BACKEND_URL || 'http://localhost:8000').replace(/\/$/, '')
const DIST = path.resolve(import.meta.dirname, 'dist')

if (!fs.existsSync(path.join(DIST, 'index.html'))) {
  console.error(`dist/ is missing. Run "npm run build" before "npm start".`)
  process.exit(1)
}

const app = express()
app.disable('x-powered-by')

// Security headers for everything this server sends.
app.use((_req, res, next) => {
  res.setHeader('X-Frame-Options', 'DENY')
  res.setHeader('X-Content-Type-Options', 'nosniff')
  next()
})

app.get('/health', (_req, res) => {
  res.json({ status: 'ok', service: 'frontend', backend: BACKEND_URL })
})

// /api/* -> BACKEND_URL/api/* (path kept as-is, Authorization header passed through).
app.use(
  createProxyMiddleware({
    target: BACKEND_URL,
    changeOrigin: true,
    pathFilter: '/api',
    // Extraction (/api/upload) runs to several minutes per document; the
    // backend allows 600s, so give the proxy the same.
    proxyTimeout: 600_000,
    on: {
      error(err, _req, res) {
        console.error('Backend proxy error:', err.message)
        if (!res.headersSent) {
          res.writeHead(502, { 'Content-Type': 'application/json' })
        }
        res.end(JSON.stringify({ error: 'Backend is unreachable. Please try again.' }))
      },
    },
  }),
)

// Built pages and assets. "extensions" lets /login resolve to /login.html etc.
app.use(express.static(DIST, { extensions: ['html'], index: 'index.html' }))

// Both services sleep on Render's free tier after 15 minutes idle, and a visit
// only wakes this one. Ping the backend as soon as we are up so it is waking
// in parallel, instead of the user's first login paying for its full cold
// start. Fire and forget: a failure here is only logged, never fatal.
async function wakeBackend(attempts = 3) {
  const url = `${BACKEND_URL}/api/health`
  for (let i = 1; i <= attempts; i++) {
    const started = Date.now()
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(90_000) })
      console.log(`Backend awake (${res.status}) after ${Date.now() - started}ms`)
      return
    } catch (err) {
      console.warn(`Backend wake-up attempt ${i}/${attempts} failed: ${err.message}`)
      if (i < attempts) await new Promise((r) => setTimeout(r, 5_000))
    }
  }
}

// While this server is up, keep the backend up too: a ping every 5 minutes is
// inside Render's 15-minute idle window. The browser pings as well while the
// app is open, which is what keeps *this* server awake.
const KEEP_AWAKE_MS = 5 * 60_000
setInterval(() => {
  fetch(`${BACKEND_URL}/api/health`, { signal: AbortSignal.timeout(60_000) }).catch((err) =>
    console.warn(`Backend keep-alive failed: ${err.message}`),
  )
}, KEEP_AWAKE_MS).unref()

app.listen(PORT, '0.0.0.0', () => {
  console.log(`Frontend listening on http://localhost:${PORT}, proxying /api -> ${BACKEND_URL}`)
  void wakeBackend()
})
