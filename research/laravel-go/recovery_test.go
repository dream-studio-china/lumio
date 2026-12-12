package probe

import (
	"bufio"
	"context"
	"crypto/sha256"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"os"
	process "os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"go.laravel.com/db"
)

// The parent controls the failure boundary through a pipe. Only the synthetic
// Core worker connects to the database. No media processor is involved.
func recoveryWorker(t *testing.T, mode string) {
	schema := os.Getenv("PROBE_SCHEMA")
	dir := os.Getenv("PROBE_OBJECTS")
	_, c := connect(t, schema)
	g, err := claim(c)
	check(t, err)
	for _, name := range []string{"segment-1", "segment-2"} {
		path := filepath.Join(dir, name)
		expected := []byte("synthetic version 2 " + name)
		if mode == "write" {
			check(t, os.WriteFile(path, expected, 0600))
			continue
		}
		data, err := os.ReadFile(path)
		if errors.Is(err, os.ErrNotExist) {
			fmt.Println("missing")
			return
		}
		check(t, err)
		if sha256.Sum256(data) != sha256.Sum256(expected) {
			fmt.Println("corrupt")
			return
		}
	}
	if mode == "write" {
		fmt.Printf("written %d\n", g)
		// The parent terminates this process before any completion transaction.
		_, _ = os.Stdin.Read(make([]byte, 1))
		t.Fatal("worker unexpectedly resumed")
	}
	check(t, db.Transaction(c, func(tx context.Context) error {
		if _, err := db.Exec(tx, "UPDATE candidate SET complete=true WHERE id=2"); err != nil {
			return err
		}
		return publish(tx, "publisher", g, false)
	}))
	fmt.Printf("published %d\n", g)
}

func runWorker(t *testing.T, mode, schema, dir, want string) {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	cmd := process.CommandContext(ctx, os.Args[0], "-test.run=^TestCrashRecovery$")
	cmd.Env = append(os.Environ(), "PROBE_MODE="+mode, "PROBE_SCHEMA="+schema, "PROBE_OBJECTS="+dir)
	cmd.Stderr = os.Stderr
	input, err := cmd.StdinPipe()
	check(t, err)
	defer input.Close()
	output, err := cmd.StdoutPipe()
	check(t, err)
	check(t, cmd.Start())
	reader := bufio.NewReader(output)
	line, readErr := reader.ReadString('\n')
	if mode == "write" && readErr == nil {
		err = cmd.Process.Kill()
	}
	rest, _ := io.ReadAll(reader)
	waitErr := cmd.Wait()
	check(t, ctx.Err())
	check(t, err)
	if readErr != nil || strings.TrimSpace(line) != want {
		t.Fatalf("%s: expected %q, got %q (%v)", mode, want, line+string(rest), readErr)
	}
	if mode == "write" {
		if waitErr == nil || cmd.ProcessState.ExitCode() != -1 {
			t.Fatalf("worker was not killed: %v", waitErr)
		}
	} else if waitErr != nil {
		t.Fatalf("worker failed: %v %s", waitErr, rest)
	}
}

func TestCrashRecovery(t *testing.T) {
	if mode := os.Getenv("PROBE_MODE"); mode != "" {
		recoveryWorker(t, mode)
		return
	}
	for _, scenario := range []string{"intact", "missing", "corrupt"} {
		t.Run(scenario, func(t *testing.T) {
			c, schema := fixture(t)
			dir := t.TempDir()
			exec(t, c, "UPDATE candidate SET approved=true")
			runWorker(t, "write", schema, dir, "written 1")
			state(t, c, 1, 0)
			if _, err := claim(c); !errors.Is(err, sql.ErrNoRows) {
				t.Fatalf("unexpired lease: %v", err)
			}
			path := filepath.Join(dir, "segment-2")
			want := scenario
			switch scenario {
			case "missing":
				check(t, os.Remove(path))
			case "corrupt":
				check(t, os.WriteFile(path, []byte("synthetic version 2 segment-X"), 0600))
			case "intact":
				want = "published 2"
			}
			exec(t, c, "UPDATE job SET expires='epoch'")
			runWorker(t, "recover", schema, dir, want)
			_, fresh := connect(t, schema)
			var generation int
			var done, complete bool
			check(t, db.From(fresh).QueryRowContext(fresh,
				"SELECT generation, done, complete FROM job JOIN candidate USING (id) WHERE id=2").Scan(&generation, &done, &complete))
			if generation != 2 || done != (scenario == "intact") || complete != done {
				t.Fatalf("unexpected recovery state: generation=%d done=%t complete=%t", generation, done, complete)
			}
			if err := publish(fresh, "publisher", 1, false); !errors.Is(err, denied) {
				t.Fatalf("late completion: %v", err)
			}
			if scenario == "intact" {
				state(t, fresh, 2, 1)
			} else {
				state(t, fresh, 1, 0)
			}
			t.Logf("worker killed after writes, replacement reported %s, late completion denied", want)
		})
	}
}
