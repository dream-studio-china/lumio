import { createApp } from 'vue'
import './style.css'
import App from './App.vue'
import PrototypeIndex from './pages/PrototypeIndex.vue'
import { readDirection } from './state/direction'
import { createViewerRouter } from './router'
import { api } from './data'
import { player } from './state/player'
import { resetSessions } from './state/player'

const direction = readDirection(location.pathname)

if (new URLSearchParams(location.search).has('reset')) resetSessions()

if (!direction) {
  // Root page: the comparison index for reviewers. It is outside the viewer interface.
  document.documentElement.dataset.direction = 'b'
  createApp(PrototypeIndex).mount('#app')
} else {
  document.documentElement.dataset.direction = direction
  const app = createApp(App)
  app.use(createViewerRouter(direction))
  app.mount('#app')
}

// Test hook for the browser checks in scripts/e2e.ts. Read-only views of prototype state.
;(window as unknown as { __lumio: unknown }).__lumio = { player, snapshot: () => JSON.parse(JSON.stringify(api.snapshot())) }
