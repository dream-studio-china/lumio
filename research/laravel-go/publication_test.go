package probe

import (
	"context"
	"crypto/rand"
	"database/sql"
	"errors"
	"fmt"
	"net/url"
	"os"
	"testing"

	"go.laravel.com/db"
	"go.laravel.com/db/postgres"
)

func check(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func connect(t *testing.T, schema string) (*db.DB, context.Context) {
	t.Helper()
	raw := os.Getenv("LUMIO_POC_DSN")
	if raw == "" {
		t.Fatal("set LUMIO_POC_DSN to a disposable PostgreSQL database")
	}
	u, err := url.Parse(raw)
	check(t, err)
	q := u.Query()
	q.Set("search_path", schema)
	u.RawQuery = q.Encode()
	d, err := db.Open(db.Config{URL: u.String(), MaxConnections: 2}, postgres.Driver)
	check(t, err)
	t.Cleanup(func() { check(t, d.Close()) })
	return d, d.Context(t.Context())
}

func exec(t *testing.T, c context.Context, query string) {
	t.Helper()
	_, err := db.Exec(c, query)
	check(t, err)
}

func fixture(t *testing.T) (context.Context, string) {
	schema := fmt.Sprintf("probe_%x", rand.Text()[:12])
	d, c := connect(t, schema)
	exec(t, c, "CREATE SCHEMA "+schema)
	t.Cleanup(func() { exec(t, context.WithoutCancel(c), "DROP SCHEMA "+schema+" CASCADE") })
	exec(t, c, "SET search_path TO "+schema)
	m := db.Migrator{DB: d, Migrations: []db.Migration{{Name: "001_publication", Run: func(tx context.Context) error {
		for _, q := range []string{
			"CREATE TABLE video (id int PRIMARY KEY, current_version int NOT NULL)",
			"CREATE TABLE candidate (id int PRIMARY KEY, approved boolean NOT NULL, complete boolean NOT NULL)",
			"CREATE TABLE job (id int PRIMARY KEY REFERENCES candidate, generation int NOT NULL, expires timestamptz NOT NULL, done boolean NOT NULL)",
			"CREATE TABLE outbox (version int PRIMARY KEY)",
			"INSERT INTO video VALUES (1,1)",
			"INSERT INTO candidate VALUES (2,false,false)",
			"INSERT INTO job VALUES (2,0,'epoch',false)",
		} {
			if _, err := db.Exec(tx, q); err != nil {
				return err
			}
		}
		return nil
	}}}}
	if os.Getenv("LUMIO_PGLITE") == "1" {
		t.Log("single backend: running migration body without the advisory lock")
		check(t, db.Transaction(c, m.Migrations[0].Run))
		return c, schema
	}
	for _, want := range []int{1, 0} {
		n, err := m.Migrate(c)
		check(t, err)
		if n != want {
			t.Fatalf("ran %d migrations, want %d", n, want)
		}
	}
	return c, schema
}

func claim(c context.Context) (int, error) {
	var generation int
	err := db.From(c).QueryRowContext(c, `
 WITH available AS (SELECT id FROM job WHERE NOT done AND expires<=clock_timestamp()
 ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
 UPDATE job SET generation=generation+1, expires=clock_timestamp()+interval '1 minute'
 FROM available WHERE job.id=available.id RETURNING generation`).Scan(&generation)
	return generation, err
}

var denied = errors.New("publication denied")
var interrupted = errors.New("injected failure")
var partialDDL = errors.New("injected partial DDL failure")

func publish(c context.Context, role string, generation int, fail bool) error {
	if role != "publisher" {
		return denied
	}
	return db.Transaction(c, func(tx context.Context) error {
		// Serialize changes to the candidate before evaluating its evidence.
		var ready bool
		err := db.From(tx).QueryRowContext(tx, "SELECT approved AND complete FROM candidate WHERE id=2 FOR UPDATE").Scan(&ready)
		if err != nil {
			return err
		}
		if !ready {
			return denied
		}
		r, err := db.Exec(tx, "UPDATE job SET done=true WHERE id=2 AND NOT done AND generation=? AND expires>clock_timestamp()", generation)
		if err != nil {
			return err
		}
		n, err := r.RowsAffected()
		if err != nil {
			return err
		}
		if n != 1 {
			return denied
		}
		if _, err = db.Exec(tx, "UPDATE video SET current_version=2 WHERE id=1"); err != nil {
			return err
		}
		if _, err = db.Exec(tx, "INSERT INTO outbox VALUES (2)"); err != nil {
			return err
		}
		if fail {
			return interrupted
		}
		return nil
	})
}

func state(t *testing.T, c context.Context, version, events int) {
	t.Helper()
	var v, n int
	check(t, db.From(c).QueryRowContext(c, "SELECT current_version,(SELECT count(*) FROM outbox) FROM video WHERE id=1").Scan(&v, &n))
	if v != version || n != events {
		t.Fatalf("version=%d events=%d, want %d/%d", v, n, version, events)
	}
}

func TestPublication(t *testing.T) {
	c, _ := fixture(t)
	first, err := claim(c)
	check(t, err)
	reject := func(role string, g int) {
		if err := publish(c, role, g, false); !errors.Is(err, denied) {
			t.Fatalf("expected denial, got %v", err)
		}
		state(t, c, 1, 0)
	}
	exec(t, c, "UPDATE candidate SET approved=true")
	reject("publisher", first)
	exec(t, c, "UPDATE candidate SET approved=false,complete=true")
	reject("publisher", first)
	exec(t, c, "UPDATE candidate SET approved=true")
	reject("viewer", first)
	exec(t, c, "UPDATE job SET expires='epoch'")
	reject("publisher", first)
	next, err := claim(c)
	check(t, err)
	if first != 1 || next != 2 {
		t.Fatalf("unexpected generations %d/%d", first, next)
	}
	reject("publisher", first)
	if err := publish(c, "publisher", next, true); !errors.Is(err, interrupted) {
		t.Fatalf("expected interruption, got %v", err)
	}
	state(t, c, 1, 0)
	check(t, publish(c, "publisher", next, false))
	if err := publish(c, "publisher", next, false); !errors.Is(err, denied) {
		t.Fatalf("duplicate returned %v", err)
	}
	state(t, c, 2, 1)
	t.Log("lease 1 expired, lease 2 reclaimed, rollback 1/0, retry and replay 2/1 (version/events)")
}

// TestMigrationRollbackAndReplay fails a migration after two DDL statements,
// checks that the schema did not survive and no migration record exists, then
// replays the same migration and checks that it applies and records once.
// PGlite cannot service the migrator's advisory-lock transaction on one
// backend, so that path runs the same migration body directly.
func TestMigrationRollbackAndReplay(t *testing.T) {
	c, _ := fixture(t)
	step := 0
	run := func(tx context.Context) error {
		step++
		for _, query := range []string{
			"CREATE TABLE migration_marker (id int PRIMARY KEY)",
			"ALTER TABLE video ADD COLUMN published_at timestamptz",
		} {
			if _, err := db.Exec(tx, query); err != nil {
				return err
			}
		}
		if step == 1 {
			return partialDDL
		}
		return nil
	}
	table := func() bool {
		present, err := db.SelectOne[bool](c, "SELECT to_regclass(?) IS NOT NULL", "migration_marker")
		check(t, err)
		return present
	}
	column := func() bool {
		present, err := db.SelectOne[bool](c, `
SELECT EXISTS (SELECT 1 FROM information_schema.columns
 WHERE table_schema=current_schema() AND table_name='video' AND column_name::text=?)`, "published_at")
		check(t, err)
		return present
	}
	if table() || column() {
		t.Fatal("partial DDL exists before the migration")
	}

	if os.Getenv("LUMIO_PGLITE") == "1" {
		t.Log("single backend: running the migration body without the advisory lock or migration record")
		if err := db.Transaction(c, run); !errors.Is(err, partialDDL) {
			t.Fatalf("expected partial DDL failure, got %v", err)
		}
		if table() || column() {
			t.Fatal("partial DDL survived the failed transaction")
		}
		check(t, db.Transaction(c, run))
		if !table() || !column() {
			t.Fatal("replayed migration did not apply")
		}
		return
	}

	recorded := func() int {
		n, err := db.SelectOne[int](c, "SELECT count(*) FROM migrations WHERE migration=?", "002_partial_ddl")
		check(t, err)
		return n
	}
	m := db.Migrator{DB: db.From(c), Migrations: []db.Migration{{Name: "002_partial_ddl", Run: run}}}
	if n, err := m.Migrate(c); !errors.Is(err, partialDDL) || n != 0 {
		t.Fatalf("first migration ran %d migrations and returned %v", n, err)
	}
	if table() || column() {
		t.Fatal("partial DDL survived the failed migration")
	}
	if n := recorded(); n != 0 {
		t.Fatalf("failed migration recorded %d times", n)
	}
	if n, err := m.Migrate(c); err != nil || n != 1 {
		t.Fatalf("replay ran %d migrations and returned %v", n, err)
	}
	if !table() || !column() {
		t.Fatal("replayed migration did not apply")
	}
	if n := recorded(); n != 1 {
		t.Fatalf("replayed migration recorded %d times", n)
	}
	if n, err := m.Migrate(c); err != nil || n != 0 {
		t.Fatalf("third migration ran %d migrations and returned %v", n, err)
	}
	t.Log("partial DDL rolled back, same migration replayed once and recorded once")
}

// TestNativeContention needs independent backends. Multiplexing one backend
// cannot prove that a competing transaction skipped an uncommitted claim.
func TestNativeContention(t *testing.T) {
	if os.Getenv("LUMIO_PGLITE") == "1" {
		t.Skip("requires native PostgreSQL sessions")
	}
	a, schema := fixture(t)
	_, b := connect(t, schema)
	exec(t, a, "UPDATE candidate SET approved=true, complete=true")
	var g int
	err := db.Transaction(a, func(tx context.Context) error {
		var err error
		g, err = claim(tx)
		if err != nil {
			return err
		}
		if _, err = claim(b); !errors.Is(err, sql.ErrNoRows) {
			return fmt.Errorf("competing claim: expected no rows, got %v", err)
		}
		return nil
	})
	check(t, err)
	start := make(chan struct{})
	results := make(chan error, 2)
	for _, c := range []context.Context{a, b} {
		go func() { <-start; results <- publish(c, "publisher", g, false) }()
	}
	close(start)
	x, y := <-results, <-results
	if !((x == nil && errors.Is(y, denied)) || (y == nil && errors.Is(x, denied))) {
		t.Fatalf("expected one success and one denial, got %v and %v", x, y)
	}
	_, fresh := connect(t, schema)
	state(t, fresh, 2, 1)
}
