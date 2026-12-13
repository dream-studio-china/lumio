// Package dbcheck contains opt-in, test-only checks for Laravel Go migrations
// against a disposable PostgreSQL 18.7 database. No production code lives in
// this package, and every test refuses to run without the container guard
// created by apps/core/scripts/check-postgres.sh.
package dbcheck

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"os"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"go.laravel.com/db"
	"go.laravel.com/db/postgres"
)

const (
	enabledEnv  = "LUMIO_DBCHECK"
	dsnEnv      = "LUMIO_DBCHECK_DSN"
	roleEnv     = "LUMIO_DBCHECK_ROLE"
	databaseEnv = "LUMIO_DBCHECK_DATABASE"

	guardPath  = "/run/lumio-dbcheck.guard"
	guardValue = "lumio-dbcheck-container-v1\n"

	serverVersion = "180007"

	rolePrefix        = "lumio_app_"
	databasePrefix    = "lumio_"
	roleSuffixHex     = 16
	passwordHexLength = 48

	holderApplication    = "lumio-dbcheck-holder"
	contenderApplication = "lumio-dbcheck-contender"
)

// TestMain checks the container-only guard only when the runner opted in. With
// no opt-in, the tests run normally and each test skips through t.Skip, so a
// host invocation is visibly skipped rather than reported as a false pass.
func TestMain(m *testing.M) {
	if os.Getenv(enabledEnv) == "1" {
		if err := harnessError(); err != nil {
			fmt.Fprintf(os.Stderr, "dbcheck: refusing to run: %v\n", err)
			os.Exit(2)
		}
	}
	os.Exit(m.Run())
}

func requireOptIn(t *testing.T) {
	t.Helper()

	if os.Getenv(enabledEnv) != "1" {
		t.Skip("dbcheck: opt-in absent; run apps/core/scripts/check-postgres.sh")
	}
}

func harnessError() error {
	if err := guardError(); err != nil {
		return err
	}
	_, _, _, err := exactDSN()

	return err
}

func guardError() error {
	info, err := os.Lstat(guardPath)
	if err != nil {
		return errors.New("container guard is missing")
	}
	if !info.Mode().IsRegular() {
		return errors.New("container guard is not a regular file")
	}
	content, err := os.ReadFile(guardPath)
	if err != nil || string(content) != guardValue {
		return errors.New("container guard is invalid")
	}

	return nil
}

// validateDSN proves the identity is exactly the runner-generated form before
// rebuilding the expected DSN: role lumio_app_<16 lowercase hex>, database
// lumio_<same suffix>, and password 48 lowercase hex. The complete string
// comparison then rejects alternate schemes, hosts, ports, users, databases,
// fragments, duplicate parameters and any query parameter other than
// sslmode=disable.
func validateDSN(raw, role, database string) error {
	if raw == "" || role == "" || database == "" {
		return errors.New("runner environment is incomplete")
	}
	if !strings.HasPrefix(role, rolePrefix) {
		return errors.New("role is not the disposable runner role")
	}
	suffix := strings.TrimPrefix(role, rolePrefix)
	if !lowerHex(suffix, roleSuffixHex) {
		return errors.New("role suffix is not 16 lowercase hex characters")
	}
	if database != databasePrefix+suffix {
		return errors.New("database does not share the role suffix")
	}
	u, err := url.Parse(raw)
	if err != nil {
		return errors.New("DSN is not a URL")
	}
	if u.Scheme != "postgres" {
		return errors.New("DSN scheme is not postgres")
	}
	if u.User == nil || u.User.Username() != role {
		return errors.New("DSN user does not match the runner role")
	}
	password, ok := u.User.Password()
	if !ok || !lowerHex(password, passwordHexLength) {
		return errors.New("DSN password is not 48 lowercase hex characters")
	}
	if raw != runnerDSN(role, password, database) {
		return errors.New("DSN does not match the exact runner form")
	}

	return nil
}

func runnerDSN(role, password, database string) string {
	return "postgres://" + role + ":" + password + "@127.0.0.1:5432/" + database + "?sslmode=disable"
}

func lowerHex(value string, size int) bool {
	if len(value) != size {
		return false
	}
	for i := 0; i < len(value); i++ {
		c := value[i]
		if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
			return false
		}
	}

	return true
}

func exactDSN() (string, string, string, error) {
	raw := os.Getenv(dsnEnv)
	role := os.Getenv(roleEnv)
	database := os.Getenv(databaseEnv)
	if err := validateDSN(raw, role, database); err != nil {
		return "", "", "", err
	}

	return raw, role, database, nil
}

func TestDSNValidation(t *testing.T) {
	requireOptIn(t)

	role := "lumio_app_0123456789abcdef"
	database := "lumio_0123456789abcdef"
	password := strings.Repeat("0123456789abcdef", 3)
	valid := runnerDSN(role, password, database)
	if err := validateDSN(valid, role, database); err != nil {
		t.Fatal("valid runner DSN was rejected")
	}

	invalid := []string{
		strings.Replace(valid, "?sslmode=disable", "?sslmode=disable&sslmode=disable", 1),
		strings.Replace(valid, "?sslmode=disable", "?sslmode=disable&host=127.0.0.1", 1),
		strings.Replace(valid, "?sslmode=disable", "?sslmode=disable&options=-csearch_path%3Dpublic", 1),
		strings.Replace(valid, "sslmode=disable", "sslmode=require", 1),
		strings.Replace(valid, "127.0.0.1", "localhost", 1),
		strings.Replace(valid, "127.0.0.1", "127.0.0.2", 1),
		strings.Replace(valid, "127.0.0.1", "[::1]", 1),
		strings.Replace(valid, "5432", "5433", 1),
		strings.Replace(valid, "postgres://", "postgresql://", 1),
		strings.Replace(valid, ":"+password+"@", ":@", 1),
		strings.Replace(valid, role, "lumio_app_other", 1),
		strings.Replace(valid, "/"+database, "/lumio_other", 1),
		valid + "#fragment",
		valid + "&sslmode=disable",
	}
	for i, raw := range invalid {
		if err := validateDSN(raw, role, database); err == nil {
			t.Fatalf("invalid DSN case %d was accepted", i)
		}
	}

	malformedIdentities := []struct {
		name     string
		role     string
		password string
		database string
	}{
		{"uppercase role suffix", "lumio_app_0123456789ABCDEF", password, "lumio_0123456789ABCDEF"},
		{"short role suffix", "lumio_app_0123456789abcde", password, "lumio_0123456789abcde"},
		{"long role suffix", "lumio_app_0123456789abcdef0", password, "lumio_0123456789abcdef0"},
		{"non-hex role suffix", "lumio_app_0123456789abcdeg", password, "lumio_0123456789abcdeg"},
		{"non-runner role", "lumio_app_review", password, "lumio_review"},
		{"database suffix mismatch", role, password, "lumio_0123456789abcdee"},
		{"uppercase database suffix", role, password, "lumio_0123456789ABCDEF"},
		{"database without suffix", role, password, "lumio_"},
		{"uppercase password", role, strings.ToUpper(password), database},
		{"short password", role, password[:passwordHexLength-1], database},
		{"long password", role, password + "0", database},
		{"non-hex password", role, strings.Repeat("g", passwordHexLength), database},
	}
	for _, item := range malformedIdentities {
		raw := runnerDSN(item.role, item.password, item.database)
		if err := validateDSN(raw, item.role, item.database); err == nil {
			t.Fatalf("matching DSN accepted malformed identity %q", item.name)
		}
	}

	t.Log("exact runner identity and DSN accepted; malformed role, database and password identities with matching DSNs were rejected, as were query overrides, duplicate and other parameters, alternate hosts and ports, and alternate schemes")
}

func TestDisposableMigrations(t *testing.T) {
	requireOptIn(t)
	verifyTarget(t)

	t.Run("apply replay rollback and recovery", testApplyReplayRollback)
	t.Run("concurrent migrate applies once", testConcurrentMigrate)
	assertNoResidual(t)
}

func TestTargetAndRole(t *testing.T) {
	requireOptIn(t)
	verifyTarget(t)

	cfg := mustConfig(t)
	conn := connect(t, cfg)
	defer closeConn(conn)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	if _, err := conn.Exec(ctx, "create role dbcheck_must_not_exist"); err == nil {
		t.Fatal("disposable role created another role")
	} else {
		var pgErr *pgconn.PgError
		if !errors.As(err, &pgErr) {
			t.Fatal("role creation failed without a SQLSTATE")
		}
		if pgErr.Code != "42501" {
			t.Fatalf("role creation failed with SQLSTATE %s, want 42501", pgErr.Code)
		}
	}

	t.Log("disposable role is not superuser, cannot create roles, cannot create in public, and cannot connect to the postgres database")
}

type fixture struct {
	cfg     *pgx.ConnConfig
	schema  string
	quoted  string
	pool    *db.DB
	pids    []int
	closed  bool
	cleaned bool
}

func newFixture(t *testing.T) *fixture {
	return newFixtureNamed(t, "lumio-dbcheck-migrator")
}

func newFixtureNamed(t *testing.T, applicationName string) *fixture {
	t.Helper()

	schema := "dbcheck_" + randomHex(t, 8)
	cfg := mustConfig(t)
	quoted := pgx.Identifier{schema}.Sanitize()

	setup := connect(t, cfg)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if _, err := setup.Exec(ctx, "create schema "+quoted); err != nil {
		closeConn(setup)
		t.Fatal("create random schema failed")
	}
	closeConn(setup)

	f := &fixture{cfg: cfg, schema: schema, quoted: quoted}
	t.Cleanup(func() { f.cleanup(t) })

	f.pool = openMigratorNamed(t, schema, applicationName)

	return f
}

func openMigrator(t *testing.T, schema string) *db.DB {
	return openMigratorNamed(t, schema, "lumio-dbcheck-migrator")
}

func openMigratorNamed(t *testing.T, schema, applicationName string) *db.DB {
	t.Helper()

	_ = validatedConfig(t)

	init := []string{"set search_path to " + pgx.Identifier{schema}.Sanitize()}
	if applicationName != "" {
		init = append(init, "set application_name = '"+applicationName+"'")
	}
	pool, err := db.Open(db.Config{
		URL:            os.Getenv(dsnEnv),
		MaxConnections: 2,
		Init:           init,
	}, postgres.Driver)
	if err != nil {
		t.Fatal("opening the migration pool failed")
	}

	return pool
}

func (f *fixture) closePool(t *testing.T) {
	t.Helper()

	if f.closed {
		return
	}
	f.closed = true
	if f.pool == nil {
		return
	}
	if err := f.pool.Close(); err != nil {
		t.Errorf("closing the migration pool failed")
	}
}

func (f *fixture) cleanup(t *testing.T) {
	t.Helper()

	if f.cleaned {
		return
	}
	f.cleaned = true
	f.closePool(t)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	conn, err := pgx.ConnectConfig(ctx, f.cfg)
	if err != nil {
		t.Errorf("cleanup connection failed")
		return
	}
	defer closeConn(conn)

	if _, err := conn.Exec(ctx, "drop schema if exists "+f.quoted+" cascade"); err != nil {
		t.Errorf("cleanup drop schema failed")
		return
	}
	var remaining int
	if err := conn.QueryRow(ctx, "select count(*) from pg_namespace where nspname=$1", f.schema).Scan(&remaining); err != nil {
		t.Errorf("cleanup verification failed")
		return
	}
	if remaining != 0 {
		t.Errorf("schema %q survived cleanup", f.schema)
	}
}

func (f *fixture) fresh(t *testing.T) (*pgx.Conn, context.Context) {
	t.Helper()

	cfg := f.cfg.Copy()
	cfg.RuntimeParams["application_name"] = "lumio-dbcheck-verify"
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	t.Cleanup(cancel)
	conn, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatal("fresh verifier connection failed")
	}
	t.Cleanup(func() { _ = conn.Close(context.WithoutCancel(context.Background())) })

	var pid int
	if err := conn.QueryRow(ctx, "select pg_backend_pid()").Scan(&pid); err != nil {
		t.Fatalf("fresh verifier identity failed")
	}
	for _, old := range f.pids {
		if old == pid {
			t.Fatalf("verifier reused migration backend %d", pid)
		}
	}

	return conn, ctx
}

func (f *fixture) recordPID(ctx context.Context) error {
	pid, err := db.SelectOne[int](ctx, "select pg_backend_pid()")
	if err != nil {
		return err
	}
	for _, old := range f.pids {
		if old == pid {
			return nil
		}
	}
	f.pids = append(f.pids, pid)

	return nil
}

func (f *fixture) migrations(fail bool, injected error) []db.Migration {
	visibility := errors.New("dbcheck: writes are not visible in the migration transaction")

	return []db.Migration{
		{
			Name: "001_create_account",
			Run: func(ctx context.Context) error {
				if err := f.recordPID(ctx); err != nil {
					return err
				}
				if err := db.From(ctx).Schema().Create(ctx, "dbcheck_account", func(table *db.Blueprint) {
					table.ID()
					table.String("email").Unique()
					table.Boolean("enabled").Default(true)
					table.Timestamps()
				}); err != nil {
					return err
				}
				_, err := db.Exec(ctx, "insert into dbcheck_account (email, enabled) values (?, ?)", "fixture@example.test", true)
				return err
			},
		},
		{
			Name: "002_create_note",
			Run: func(ctx context.Context) error {
				if err := f.recordPID(ctx); err != nil {
					return err
				}
				if err := db.From(ctx).Schema().Create(ctx, "dbcheck_note", func(table *db.Blueprint) {
					table.ID()
					table.BigInteger("account_id")
					table.String("body")
					table.Timestamps()
				}); err != nil {
					return err
				}
				_, err := db.Exec(ctx, "insert into dbcheck_note (account_id, body) values (?, ?)", 1, "fixture note")
				return err
			},
		},
		{
			Name: "003_injected_failure",
			Run: func(ctx context.Context) error {
				if err := f.recordPID(ctx); err != nil {
					return err
				}
				if err := db.From(ctx).Schema().Create(ctx, "dbcheck_extension", func(table *db.Blueprint) {
					table.ID()
					table.BigInteger("account_id")
					table.String("body")
				}); err != nil {
					return err
				}
				if _, err := db.Exec(ctx, "insert into dbcheck_extension (account_id, body) values (?, ?)", 1, "extension row"); err != nil {
					return err
				}
				if _, err := db.Exec(ctx, "update dbcheck_account set email=? where id=?", "mutated@example.test", 1); err != nil {
					return err
				}

				email, err := db.SelectOne[string](ctx, "select email from dbcheck_account where id=?", 1)
				if err != nil {
					return err
				}
				if email != "mutated@example.test" {
					return visibility
				}
				body, err := db.SelectOne[string](ctx, "select body from dbcheck_extension where account_id=?", 1)
				if err != nil {
					return err
				}
				if body != "extension row" {
					return visibility
				}

				if fail {
					return injected
				}
				return nil
			},
		},
	}
}

func testApplyReplayRollback(t *testing.T) {
	f := newFixture(t)

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	injected := errors.New("dbcheck: injected failure after DDL and DML")
	baselineNames := []string{"001_create_account", "002_create_note"}
	recoveryNames := []string{"001_create_account", "002_create_note", "003_injected_failure"}
	base := f.migrations(false, nil)[:2]
	if ran, err := (db.Migrator{DB: f.pool, Migrations: base}).Migrate(ctx); err != nil || ran != 2 {
		t.Fatalf("apply ran=%d, want 2 with nil error", ran)
	}
	if ran, err := (db.Migrator{DB: f.pool, Migrations: base}).Migrate(ctx); err != nil || ran != 0 {
		t.Fatalf("replay ran=%d, want 0 with nil error", ran)
	}
	conn, verifyCtx := f.fresh(t)
	if names := journalNames(t, verifyCtx, conn, f.qualified("migrations")); !slices.Equal(names, baselineNames) {
		t.Fatalf("journal names after apply and replay=%v, want %v", names, baselineNames)
	}
	if got := f.rowCount(t, ctx, "dbcheck_account"); got != 1 {
		t.Fatalf("account rows after replay=%d, want 1", got)
	}
	if got := f.rowCount(t, ctx, "dbcheck_note"); got != 1 {
		t.Fatalf("note rows after replay=%d, want 1", got)
	}
	t.Logf("apply=2 replay=0 journal=%v account=1 note=1", baselineNames)

	all := f.migrations(true, injected)
	if ran, err := (db.Migrator{DB: f.pool, Migrations: all}).Migrate(ctx); !errors.Is(err, injected) || ran != 0 {
		t.Fatalf("injected run ran=%d, want 0 with the injected failure", ran)
	}
	f.closePool(t)

	conn, verifyCtx = f.fresh(t)
	var extension bool
	var journal, failedJournal, accounts, notes int
	var email string
	err := conn.QueryRow(verifyCtx, `
SELECT to_regclass($1) IS NOT NULL,
       (SELECT count(*) FROM `+f.qualified("migrations")+`),
       (SELECT count(*) FROM `+f.qualified("migrations")+` WHERE migration=$2),
       (SELECT count(*) FROM `+f.qualified("dbcheck_account")+`),
       (SELECT count(*) FROM `+f.qualified("dbcheck_note")+`),
       (SELECT email FROM `+f.qualified("dbcheck_account")+` WHERE id=1)`,
		f.qualified("dbcheck_extension"), "003_injected_failure").Scan(
		&extension, &journal, &failedJournal, &accounts, &notes, &email,
	)
	if err != nil {
		t.Fatalf("fresh verification after injected failure failed")
	}
	if extension || journal != 2 || failedJournal != 0 || accounts != 1 || notes != 1 || email != "fixture@example.test" {
		t.Fatalf("residual state after injected failure: extension=%t journal=%d failed=%d accounts=%d notes=%d email=%q",
			extension, journal, failedJournal, accounts, notes, email)
	}
	if names := journalNames(t, verifyCtx, conn, f.qualified("migrations")); !slices.Equal(names, baselineNames) {
		t.Fatalf("journal names after injected failure=%v, want %v", names, baselineNames)
	}
	t.Logf("injected failure: extension absent, journal=%v failed-entry=0 account=1 note=1 email=original (fresh connection)", baselineNames)

	fixed := f.migrations(false, nil)
	recovery := openMigrator(t, f.schema)
	if ran, err := (db.Migrator{DB: recovery, Migrations: fixed}).Migrate(ctx); err != nil || ran != 1 {
		_ = recovery.Close()
		t.Fatalf("recovery ran=%d, want 1 with nil error", ran)
	}
	if ran, err := (db.Migrator{DB: recovery, Migrations: fixed}).Migrate(ctx); err != nil || ran != 0 {
		_ = recovery.Close()
		t.Fatalf("recovery replay ran=%d, want 0 with nil error", ran)
	}
	if err := recovery.Close(); err != nil {
		t.Errorf("closing the recovery pool failed")
	}

	conn, verifyCtx = f.fresh(t)
	var extensionRows int
	err = conn.QueryRow(verifyCtx, `
SELECT (SELECT count(*) FROM `+f.qualified("dbcheck_extension")+`),
       (SELECT count(*) FROM `+f.qualified("migrations")+`),
       (SELECT count(*) FROM `+f.qualified("migrations")+` WHERE migration=$1),
       (SELECT email FROM `+f.qualified("dbcheck_account")+` WHERE id=1)`,
		"003_injected_failure").Scan(&extensionRows, &journal, &failedJournal, &email)
	if err != nil {
		t.Fatalf("fresh verification after recovery failed")
	}
	if extensionRows != 1 || journal != 3 || failedJournal != 1 || email != "mutated@example.test" {
		t.Fatalf("recovery state: extension=%d journal=%d recorded=%d email=%q", extensionRows, journal, failedJournal, email)
	}
	if names := journalNames(t, verifyCtx, conn, f.qualified("migrations")); !slices.Equal(names, recoveryNames) {
		t.Fatalf("journal names after recovery=%v, want %v", names, recoveryNames)
	}
	t.Logf("recovery=1 replay=0 extension=1 journal=%v recorded=1 email=mutated (fresh connection)", recoveryNames)
}

func testConcurrentMigrate(t *testing.T) {
	f := newFixtureNamed(t, holderApplication)
	second := openMigratorNamed(t, f.schema, contenderApplication)
	secondClosed := false
	closeSecond := func() {
		if secondClosed {
			return
		}
		secondClosed = true
		if err := second.Close(); err != nil {
			t.Errorf("closing the second pool failed")
		}
	}
	t.Cleanup(closeSecond)

	var once sync.Once
	started := make(chan struct{})
	release := make(chan struct{})
	startSecond := make(chan struct{})
	firstFinished := make(chan struct{})
	secondFinished := make(chan struct{})
	var releaseOnce, startSecondOnce sync.Once
	releaseFirst := func() { releaseOnce.Do(func() { close(release) }) }
	allowSecond := func() { startSecondOnce.Do(func() { close(startSecond) }) }
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	t.Cleanup(func() {
		releaseFirst()
		allowSecond()
		cancel()
		timer := time.NewTimer(5 * time.Second)
		defer timer.Stop()
		for _, done := range []<-chan struct{}{firstFinished, secondFinished} {
			select {
			case <-done:
			case <-timer.C:
				t.Errorf("migration workers did not stop")
				return
			}
		}
	})

	migrations := []db.Migration{{
		Name: "001_blocked_create",
		Run: func(ctx context.Context) error {
			once.Do(func() { close(started) })
			select {
			case <-release:
			case <-ctx.Done():
				return ctx.Err()
			}
			if err := f.recordPID(ctx); err != nil {
				return err
			}
			if err := db.From(ctx).Schema().Create(ctx, "dbcheck_contended", func(table *db.Blueprint) {
				table.ID()
				table.String("label").Unique()
			}); err != nil {
				return err
			}
			_, err := db.Exec(ctx, "insert into dbcheck_contended (label) values (?)", "only once")
			return err
		},
	}}

	type result struct {
		ran int
		err error
	}
	results := make(chan result, 2)

	go func() {
		defer close(firstFinished)
		ran, err := (db.Migrator{DB: f.pool, Migrations: migrations}).Migrate(ctx)
		results <- result{ran, err}
	}()
	go func() {
		defer close(secondFinished)
		<-startSecond
		ran, err := (db.Migrator{DB: second, Migrations: migrations}).Migrate(ctx)
		results <- result{ran, err}
	}()

	select {
	case <-started:
	case <-ctx.Done():
		t.Fatal("first migration did not reach the barrier")
	}
	allowSecond()
	waitForBlocked(t, f.cfg, holderApplication, contenderApplication)
	releaseFirst()

	first, secondResult := <-results, <-results
	if first.err != nil || secondResult.err != nil {
		t.Fatal("concurrent migrate returned an error")
	}
	if !((first.ran == 1 && secondResult.ran == 0) || (first.ran == 0 && secondResult.ran == 1)) {
		t.Fatalf("concurrent migrate ran=%d and %d, want one 1 and one 0", first.ran, secondResult.ran)
	}

	f.closePool(t)
	closeSecond()

	conn, verifyCtx := f.fresh(t)
	names := journalNames(t, verifyCtx, conn, f.qualified("migrations"))
	if !slices.Equal(names, []string{"001_blocked_create"}) {
		t.Fatalf("journal names after contention=%v, want [001_blocked_create]", names)
	}
	var rows int
	if err := conn.QueryRow(verifyCtx, "select count(*) from "+f.qualified("dbcheck_contended")).Scan(&rows); err != nil {
		t.Fatalf("fresh verification after contention failed")
	}
	if rows != 1 {
		t.Fatalf("after contention rows=%d, want 1", rows)
	}
	t.Log("concurrent migrate: contended advisory lock observed, one application, one no-op, journal=[001_blocked_create] row=1 (fresh connection)")
}

func waitForBlocked(t *testing.T, base *pgx.ConnConfig, holder, contender string) {
	t.Helper()

	cfg := base.Copy()
	cfg.RuntimeParams["application_name"] = "lumio-dbcheck-observer"
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	conn, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatal("blocked-migration observer connection failed")
	}
	defer closeConn(conn)

	for {
		var blocked int
		err := conn.QueryRow(ctx, `
SELECT count(*)
FROM pg_stat_activity waiter
JOIN LATERAL unnest(pg_blocking_pids(waiter.pid)) AS blocker(pid) ON true
JOIN pg_stat_activity holder ON holder.pid = blocker.pid
WHERE waiter.application_name = $1
  AND waiter.wait_event_type = 'Lock'
  AND holder.application_name = $2`, contender, holder).Scan(&blocked)
		if err != nil {
			t.Fatal("blocked-migration query failed")
		}
		if blocked > 0 {
			return
		}
		select {
		case <-ctx.Done():
			t.Fatal("contender did not block on the holder advisory lock")
		case <-time.After(10 * time.Millisecond):
		}
	}
}

func verifyTarget(t *testing.T) {
	t.Helper()

	cfg := mustConfig(t)
	conn := connect(t, cfg)
	defer closeConn(conn)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	var role, database, version string
	var superuser, createRole, createDB, bypassRLS, readAll bool
	var databaseCreate, databaseConnect, otherDatabaseConnect, publicCreate bool
	err := conn.QueryRow(ctx, `
SELECT current_user, current_database(), current_setting('server_version_num'),
       r.rolsuper, r.rolcreaterole, r.rolcreatedb, r.rolbypassrls,
       pg_has_role(current_user, 'pg_read_all_data', 'MEMBER'),
       has_database_privilege(current_user, current_database(), 'CREATE'),
       has_database_privilege(current_user, current_database(), 'CONNECT'),
       has_database_privilege(current_user, 'postgres', 'CONNECT'),
       has_schema_privilege(current_user, 'public', 'CREATE')
FROM pg_roles r
WHERE r.rolname = current_user`).Scan(
		&role, &database, &version,
		&superuser, &createRole, &createDB, &bypassRLS, &readAll,
		&databaseCreate, &databaseConnect, &otherDatabaseConnect, &publicCreate,
	)
	if err != nil {
		t.Fatalf("target query failed")
	}
	if role != os.Getenv(roleEnv) || database != os.Getenv(databaseEnv) {
		t.Fatal("connected identity does not match the runner target")
	}
	if version != serverVersion {
		t.Fatalf("server_version_num=%s, want %s", version, serverVersion)
	}
	if superuser || createRole || createDB || bypassRLS || readAll {
		t.Fatal("disposable role has elevated attributes")
	}
	if !databaseCreate || !databaseConnect {
		t.Fatal("disposable role cannot create a schema in its database")
	}
	if otherDatabaseConnect {
		t.Fatal("disposable role can connect to the postgres database")
	}
	if publicCreate {
		t.Fatal("disposable role can create objects in the public schema")
	}
}

func assertNoResidual(t *testing.T) {
	t.Helper()

	cfg := mustConfig(t)
	conn := connect(t, cfg)
	defer closeConn(conn)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	var schemas, tables int
	err := conn.QueryRow(ctx, `
SELECT (SELECT count(*) FROM pg_namespace WHERE starts_with(nspname, 'dbcheck_')),
       (SELECT count(*) FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p')
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_toast%')`).Scan(&schemas, &tables)
	if err != nil {
		t.Fatalf("residual query failed")
	}
	if schemas != 0 || tables != 0 {
		t.Fatalf("residual schemas=%d user tables=%d, want 0/0", schemas, tables)
	}
	t.Log("no residual dbcheck schemas or user tables")
}

func (f *fixture) qualified(name string) string {
	return pgx.Identifier{f.schema, name}.Sanitize()
}

func journalNames(t *testing.T, ctx context.Context, conn *pgx.Conn, table string) []string {
	t.Helper()

	rows, err := conn.Query(ctx, "select migration from "+table+" order by migration")
	if err != nil {
		t.Fatalf("journal name query failed")
	}
	defer rows.Close()

	var names []string
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			t.Fatalf("journal name scan failed")
		}
		names = append(names, name)
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("journal name iteration failed")
	}

	return names
}

func (f *fixture) rowCount(t *testing.T, ctx context.Context, table string) int {
	t.Helper()

	var count int
	if err := f.pool.QueryRowContext(ctx, "select count(*) from "+f.qualified(table)).Scan(&count); err != nil {
		t.Fatalf("row count for %s failed", table)
	}

	return count
}

func validatedConfig(t *testing.T) *pgx.ConnConfig {
	t.Helper()

	raw, role, database, err := exactDSN()
	if err != nil {
		t.Fatal("DSN validation failed")
	}
	cfg, err := pgx.ParseConfig(raw)
	if err != nil {
		t.Fatal("DSN parsing failed")
	}
	if cfg.Host != "127.0.0.1" || cfg.Port != 5432 || cfg.User != role || cfg.Database != database {
		t.Fatal("effective DSN target does not match the runner target")
	}
	if cfg.TLSConfig != nil {
		t.Fatal("effective DSN enables TLS")
	}
	if len(cfg.Fallbacks) != 0 {
		t.Fatal("effective DSN has fallbacks")
	}
	if len(cfg.RuntimeParams) != 0 {
		t.Fatal("effective DSN has runtime overrides")
	}

	return cfg
}

func mustConfig(t *testing.T) *pgx.ConnConfig {
	t.Helper()

	cfg := validatedConfig(t)
	if cfg.RuntimeParams == nil {
		cfg.RuntimeParams = make(map[string]string)
	}
	cfg.RuntimeParams["application_name"] = "lumio-dbcheck"

	return cfg
}

func connect(t *testing.T, cfg *pgx.ConnConfig) *pgx.Conn {
	t.Helper()

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	conn, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatal("database connection failed")
	}

	return conn
}

func closeConn(conn *pgx.Conn) {
	if conn != nil {
		_ = conn.Close(context.WithoutCancel(context.Background()))
	}
}

func randomHex(t *testing.T, size int) string {
	t.Helper()

	buffer := make([]byte, size)
	if _, err := rand.Read(buffer); err != nil {
		t.Fatal("random source failed")
	}

	return hex.EncodeToString(buffer)
}
