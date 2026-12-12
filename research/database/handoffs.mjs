// Run a disposable copy beside the pinned PGlite dependency.
import { readFile } from 'node:fs/promises'
import { strict as assert } from 'node:assert'
import { PGlite } from '@electric-sql/pglite'

const sql = await readFile(new URL('./handoffs.sql', import.meta.url), 'utf8')
const db = new PGlite()
try {
  console.log((await db.query('show server_version')).rows[0].server_version)
  for (let run = 1; run <= 2; run++) {
    const output = await db.exec(sql)
    const result = output.at(-2).rows[0].result
    const counts = output.at(-3).rows[0]
    assert.deepEqual(counts, { challenges: 360, sessions: 101, reservations: 360 })
    console.log('Matches before LIMIT', counts)
    const plans = output.filter(item => item.rows[0]?.['QUERY PLAN'])
    assert.equal(plans.length, 3)
    for (const item of plans) {
      const plan = item.rows[0]['QUERY PLAN'][0].Plan
      assert.equal(plan['Actual Rows'], 25)
      const scans = []
      function visit(node) {
        if (node['Relation Name']) {
          scans.push([node['Relation Name'], node['Index Name'] ?? node['Node Type'],
            node['Plan Rows'], node['Actual Rows']])
        }
        for (const child of node.Plans ?? []) visit(child)
      }
      visit(plan)
      console.log(scans)
    }
    assert.match(result, /^PASS:/)
    const tables = await db.query("SELECT relname FROM pg_class WHERE relnamespace=pg_my_temp_schema() AND relkind='r'")
    assert.equal(tables.rows.length, 0)
    console.log(run, result)
  }
} finally {
  await db.close()
}
