// Optional embedded runner. Install the pinned dependency in a disposable directory.
import { readFile } from 'node:fs/promises'
import { strict as assert } from 'node:assert'
import { PGlite } from '@electric-sql/pglite'

const sql = await readFile(new URL('./constraints.sql', import.meta.url), 'utf8')
const db = new PGlite()
try {
  console.log((await db.query('show server_version')).rows[0].server_version)
  for (let run = 1; run <= 2; run++) {
    const results = await db.exec(sql)
    const result = results.at(-2).rows[0].result
    assert.match(result, /^PASS:/)
    const cleanup = await db.query("select to_regclass('pg_temp.videos') is null as clean")
    assert.equal(cleanup.rows[0].clean, true)
    console.log(run, result)
  }
} finally {
  await db.close()
}
