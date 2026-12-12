// Run a temporary copy from the module directory with dependencies beside the copy.
import { PGlite } from '@electric-sql/pglite'
import { PGLiteSocketServer } from '@electric-sql/pglite-socket'
import { spawn } from 'node:child_process'
import { once } from 'node:events'

const db = await PGlite.create()
const server = new PGLiteSocketServer({ db, host: '127.0.0.1', port: 58475, maxConnections: 4 })
await server.start()
try {
  const child = spawn('go', ['test', '-v', '-timeout=25s', '-count=3', './...'], {
    stdio: 'inherit',
    env: {
      ...process.env,
      LUMIO_PGLITE: '1',
      LUMIO_POC_DSN: 'postgres://postgres@127.0.0.1:58475/postgres?sslmode=disable&default_query_exec_mode=simple_protocol',
    },
  })
  const [code] = await once(child, 'exit')
  process.exitCode = code ?? 1
} finally {
  await server.stop()
  await db.close()
}
