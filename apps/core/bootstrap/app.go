package bootstrap

import (
	"errors"
	"log/slog"
	"os"

	laravel "go.laravel.com"
	"go.laravel.com/config"
)

const (
	healthPath    = "/up"
	healthAppName = "Lumio"
)

// errUnexpectedHealthInventory keeps construction from accepting framework or
// package routes that this entry point did not register.
var errUnexpectedHealthInventory = errors.New("bootstrap: unexpected health route inventory")

// NewHealth builds the pinned Laravel Go kernel with only its internal health
// endpoint. The key must be a canonical base64:... value; it is validated
// defensively even though the caller also checks it. The caller owns the
// returned App and must close it.
func NewHealth(key string) (*laravel.App, error) {
	return newHealth(key, func(app *laravel.App) bool {
		return len(app.Routes()) == 0
	})
}

func newHealth(key string, inventoryOK func(*laravel.App) bool) (*laravel.App, error) {
	valid := validAppKey(func(name string) (string, bool) {
		return key, name == "APP_KEY"
	})
	if !valid {
		return nil, ErrInvalidConfig
	}

	env := config.NewEnv(map[string]string{"APP_KEY": key})
	app, err := laravel.New(laravel.Options{
		Config: healthConfig(env),
		Env:    env,
		// Supplying the logger prevents the framework from constructing any
		// default sink. The outer guard owns all records; the kernel emits none.
		Logger: slog.New(slog.DiscardHandler),
		Routes: laravel.Routes{Health: healthPath},
	})
	if err != nil {
		return nil, err
	}
	if !inventoryOK(app) {
		_ = app.Close()
		return nil, errUnexpectedHealthInventory
	}

	return app, nil
}

// healthConfig derives a deterministic configuration from an environment that
// holds only the supplied key. The process environment, .env files, cached
// configuration, host credentials, and external services are excluded.
func healthConfig(env *config.Env) *config.Config {
	cfg := config.FromEnv(env)

	// os.DevNull cannot contain a public or storage directory, so the static
	// fallback and every runtime path resolve to a non-directory.
	cfg.App.Name = healthAppName
	cfg.App.Env = config.Production
	cfg.App.Debug = false
	cfg.App.URL = "http://localhost"
	cfg.App.BasePath = os.DevNull
	cfg.App.Cloud = false

	cfg.Database = config.Database{}
	cfg.Cache = config.Cache{Store: "memory", Prefix: "lumio_cache_"}
	cfg.Session.Driver = "memory"
	cfg.Session.Connection = ""
	cfg.Session.Table = ""

	cfg.Log = config.Log{}
	cfg.Inertia = config.Inertia{}
	cfg.Features = config.Features{Store: "memory"}
	cfg.Broadcasting = config.Broadcasting{
		Connection: "discard",
		Connections: map[string]config.BroadcastConnection{
			"discard": {Driver: "discard"},
		},
	}
	cfg.Reverb = config.Reverb{}
	cfg.Filesystems = config.Filesystems{
		Default: "local",
		Disks: map[string]config.Disk{
			// The kernel requires a default disk. It is unmounted, and its root
			// is the null device, so nothing is served or written.
			"local": config.LocalDisk{Root: os.DevNull},
		},
	}
	cfg.Mail.Mailer = "log"
	cfg.Mail.Resend = config.Resend{}
	cfg.Mail.SES = config.SES{}
	cfg.Mail.QueueConnection = ""
	cfg.Mail.Queue = ""
	cfg.Mail.Failover = nil
	cfg.Social = config.Social{}
	cfg.Queue = config.Queue{
		Default: "discard",
		Connections: map[string]config.QueueConnection{
			"discard": {Driver: "discard", Queue: "default"},
		},
	}
	cfg.Redis = config.Redis{}
	cfg.Search = config.Search{Engine: "discard"}
	cfg.Tracing = config.Tracing{}
	cfg.Workflow = config.Workflow{Store: "memory"}
	cfg.Cloud = config.LaravelCloud{}

	return cfg
}
