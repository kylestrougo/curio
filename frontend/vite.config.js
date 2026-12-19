import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The Flask backend in dev. Everything it owns is proxied through so that
// `npm run dev` behaves exactly like the production single-origin deploy.
const backend = 'http://127.0.0.1:5000';

// Two builds from one codebase:
// - default: the Pi's frontend, served by Flask from frontend/dist.
// - demo (`npm run build:demo`): the public showcase — same app with
//   VITE_DEMO baked in, so api.js answers from fixtures and no backend is
//   needed. Built into ../site with a relative base; the Pages workflow
//   (.github/workflows/pages.yml) publishes that folder to
//   kylestrougo.github.io/curio/. (Not ../docs — that folder holds the
//   project's actual documentation.)
// Baked into the bundle at build time and shown at the foot of Settings, so
// "is the phone actually running the new app?" is answerable by eye instead
// of by archaeology.
const buildStamp = new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC';

export default defineConfig(({ mode }) => {
  const demo = mode === 'demo';
  return {
    base: demo ? './' : '/',
    define: {
      'import.meta.env.VITE_DEMO': JSON.stringify(demo ? '1' : '0'),
      __BUILD_STAMP__: JSON.stringify(buildStamp),
    },
    plugins: [react()],
    server: {
      port: 5173,
      // The seed pool lives one level up in shared/ (the backend's warm-cache
      // job reads the same file); without this the dev server refuses to serve
      // imports from outside the frontend root. Build output is unaffected.
      fs: { allow: ['..'] },
      proxy: {
        // The one-letter prefixes are anchored as ^/d/ etc. — a bare '/s'
        // string-matches every path that merely starts with it, and dev served
        // nothing because '/src/main.jsx' was proxied to Flask.
        '/api': { target: backend, changeOrigin: false },
        '^/d/': { target: backend, changeOrigin: false },
        '^/s/': { target: backend, changeOrigin: false },
        '^/unsub/': { target: backend, changeOrigin: false },
      },
    },
    build: {
      outDir: demo ? '../site' : 'dist',
      emptyOutDir: true,
    },
  };
});
