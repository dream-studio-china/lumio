package bootstrap_test

import (
	"encoding/base64"
	"errors"
	"fmt"
	"reflect"
	"strings"
	"testing"

	"app/bootstrap"
)

func validAppKey() string {
	raw := make([]byte, 32)
	for i := range raw {
		raw[i] = byte(i + 1)
	}
	return "base64:" + base64.StdEncoding.EncodeToString(raw)
}

func lookup(values map[string]string) func(string) (string, bool) {
	return func(name string) (string, bool) {
		value, ok := values[name]
		return value, ok
	}
}

func TestLoadConfigAcceptsExplicitValues(t *testing.T) {
	cases := []struct {
		name string
		env  map[string]string
		host string
		port uint16
		addr string
	}{
		{
			name: "defaults",
			env:  map[string]string{"APP_KEY": validAppKey()},
			host: "127.0.0.1",
			port: 8080,
			addr: "127.0.0.1:8080",
		},
		{
			name: "debug literal false",
			env:  map[string]string{"APP_KEY": validAppKey(), "APP_DEBUG": "false"},
			host: "127.0.0.1",
			port: 8080,
			addr: "127.0.0.1:8080",
		},
		{
			name: "ipv4 loopback",
			env:  map[string]string{"APP_KEY": validAppKey(), "SERVER_HOST": "127.0.0.2", "SERVER_PORT": "443"},
			host: "127.0.0.2",
			port: 443,
			addr: "127.0.0.2:443",
		},
		{
			name: "ipv6 loopback",
			env:  map[string]string{"APP_KEY": validAppKey(), "SERVER_HOST": "::1"},
			host: "::1",
			port: 8080,
			addr: "[::1]:8080",
		},
		{
			name: "ipv6 canonicalized",
			env:  map[string]string{"APP_KEY": validAppKey(), "SERVER_HOST": "0:0:0:0:0:0:0:1", "SERVER_PORT": "65535"},
			host: "::1",
			port: 65535,
			addr: "[::1]:65535",
		},
		{
			name: "lowest port",
			env:  map[string]string{"APP_KEY": validAppKey(), "SERVER_PORT": "1"},
			host: "127.0.0.1",
			port: 1,
			addr: "127.0.0.1:1",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfg, err := bootstrap.LoadConfig(lookup(tc.env))
			if err != nil {
				t.Fatalf("LoadConfig() error = %v", err)
			}
			if cfg.Host != tc.host || cfg.Port != tc.port {
				t.Fatalf("LoadConfig() = %#v, want host %q port %d", cfg, tc.host, tc.port)
			}
			if cfg.Addr() != tc.addr {
				t.Fatalf("Addr() = %q, want %q", cfg.Addr(), tc.addr)
			}
		})
	}
}

func TestLoadConfigRejectsInvalidValues(t *testing.T) {
	validKey := validAppKey()
	encoded := strings.TrimPrefix(validKey, "base64:")
	raw31 := make([]byte, 31)
	raw33 := make([]byte, 33)
	for i := range raw31 {
		raw31[i] = byte(i + 1)
	}
	for i := range raw33 {
		raw33[i] = byte(i + 1)
	}

	nonCanonical := []byte(encoded)
	alphabet := "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
	last := len(nonCanonical) - 2
	index := strings.IndexByte(alphabet, nonCanonical[last])
	if index < 0 || index%4 != 0 {
		t.Fatalf("test fixture last base64 character is not canonical: %q", nonCanonical[last])
	}
	nonCanonical[last] = alphabet[index+1]

	cases := []struct {
		name string
		env  map[string]string
	}{
		{name: "key missing", env: map[string]string{}},
		{name: "key empty", env: map[string]string{"APP_KEY": ""}},
		{name: "key without prefix", env: map[string]string{"APP_KEY": encoded}},
		{name: "key wrong prefix", env: map[string]string{"APP_KEY": "BASE64:" + encoded}},
		{name: "key prefix only", env: map[string]string{"APP_KEY": "base64:"}},
		{name: "key 31 bytes", env: map[string]string{"APP_KEY": "base64:" + base64.StdEncoding.EncodeToString(raw31)}},
		{name: "key 33 bytes", env: map[string]string{"APP_KEY": "base64:" + base64.StdEncoding.EncodeToString(raw33)}},
		{name: "key all zero", env: map[string]string{"APP_KEY": "base64:" + base64.StdEncoding.EncodeToString(make([]byte, 32))}},
		{name: "key trailing newline", env: map[string]string{"APP_KEY": validKey + "\n"}},
		{name: "key embedded linebreak", env: map[string]string{"APP_KEY": "base64:" + encoded[:10] + "\n" + encoded[10:]}},
		{name: "key embedded space", env: map[string]string{"APP_KEY": "base64:" + encoded[:10] + " " + encoded[10:]}},
		{name: "key noncanonical trailing bits", env: map[string]string{"APP_KEY": "base64:" + string(nonCanonical)}},
		{name: "key invalid alphabet", env: map[string]string{"APP_KEY": "base64:" + strings.Repeat("!", 44)}},
		{name: "debug true", env: map[string]string{"APP_KEY": validKey, "APP_DEBUG": "true"}},
		{name: "debug one", env: map[string]string{"APP_KEY": validKey, "APP_DEBUG": "1"}},
		{name: "debug empty", env: map[string]string{"APP_KEY": validKey, "APP_DEBUG": ""}},
		{name: "debug uppercase", env: map[string]string{"APP_KEY": validKey, "APP_DEBUG": "FALSE"}},
		{name: "debug trailing space", env: map[string]string{"APP_KEY": validKey, "APP_DEBUG": "false "}},
		{name: "host empty", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": ""}},
		{name: "host localhost", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "localhost"}},
		{name: "host wildcard ipv4", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "0.0.0.0"}},
		{name: "host wildcard ipv6", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "::"}},
		{name: "host non-loopback", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "192.0.2.1"}},
		{name: "host with port", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "127.0.0.1:8080"}},
		{name: "host bracketed ipv6", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "[::1]"}},
		{name: "host zone", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "::1%lo0"}},
		{name: "host trailing space", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "127.0.0.1 "}},
		{name: "host dns name", env: map[string]string{"APP_KEY": validKey, "SERVER_HOST": "example.invalid"}},
		{name: "port empty", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": ""}},
		{name: "port zero", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "0"}},
		{name: "port too high", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "65536"}},
		{name: "port signed", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "+8080"}},
		{name: "port negative", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "-1"}},
		{name: "port leading zero", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "08080"}},
		{name: "port zero padded", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "00000"}},
		{name: "port whitespace", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": " 8080"}},
		{name: "port linebreak", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "8080\n"}},
		{name: "port non-decimal", env: map[string]string{"APP_KEY": validKey, "SERVER_PORT": "80a0"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := bootstrap.LoadConfig(lookup(tc.env)); !errors.Is(err, bootstrap.ErrInvalidConfig) {
				t.Fatalf("LoadConfig() error = %v, want ErrInvalidConfig", err)
			}
		})
	}
}

func TestLoadConfigDoesNotUseAmbientState(t *testing.T) {
	t.Setenv("APP_KEY", validAppKey())
	t.Setenv("APP_DEBUG", "true")
	t.Setenv("SERVER_HOST", "0.0.0.0")
	t.Setenv("SERVER_PORT", "1")

	if _, err := bootstrap.LoadConfig(func(string) (string, bool) { return "", false }); !errors.Is(err, bootstrap.ErrInvalidConfig) {
		t.Fatalf("LoadConfig() ignored no values but error = %v", err)
	}

	cfg, err := bootstrap.LoadConfig(func(name string) (string, bool) {
		if name == "APP_KEY" {
			return validAppKey(), true
		}
		return "", false
	})
	if err != nil {
		t.Fatalf("LoadConfig() error = %v", err)
	}
	if cfg.Host != "127.0.0.1" || cfg.Port != 8080 {
		t.Fatalf("LoadConfig() = %#v, want defaults", cfg)
	}
}

func TestLoadConfigRejectsNilLookup(t *testing.T) {
	if _, err := bootstrap.LoadConfig(nil); !errors.Is(err, bootstrap.ErrInvalidConfig) {
		t.Fatalf("LoadConfig(nil) error = %v, want ErrInvalidConfig", err)
	}
}

func TestLoadConfigIsDeterministicAndDoesNotRetainKey(t *testing.T) {
	key := validAppKey()
	values := map[string]string{
		"APP_KEY":     key,
		"SERVER_HOST": "::1",
		"SERVER_PORT": "8443",
	}
	first, err := bootstrap.LoadConfig(lookup(values))
	if err != nil {
		t.Fatalf("LoadConfig() error = %v", err)
	}
	second, err := bootstrap.LoadConfig(lookup(values))
	if err != nil {
		t.Fatalf("LoadConfig() error = %v", err)
	}
	if !reflect.DeepEqual(first, second) {
		t.Fatalf("LoadConfig() is not deterministic: %#v != %#v", first, second)
	}

	rendered := fmt.Sprintf("%#v %+v %v", first, first, first.Addr())
	for _, fragment := range []string{key, strings.TrimPrefix(key, "base64:")} {
		if strings.Contains(rendered, fragment) {
			t.Fatal("validated configuration retained APP_KEY")
		}
	}
}
