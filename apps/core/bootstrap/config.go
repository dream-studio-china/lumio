package bootstrap

import (
	"encoding/base64"
	"errors"
	"net"
	"net/netip"
	"strconv"
)

const (
	defaultServerHost = "127.0.0.1"
	defaultServerPort = uint16(8080)
	appKeyPrefix      = "base64:"
)

// ErrInvalidConfig is returned for every rejected configuration. It never
// includes the supplied value, so callers cannot echo configuration data.
var ErrInvalidConfig = errors.New("bootstrap: invalid configuration")

// Config is the validated listener configuration. It deliberately does not
// hold APP_KEY or any other credential.
type Config struct {
	Host string
	Port uint16
}

// Addr returns the validated listener address. Host is a canonical literal IP.
func (c Config) Addr() string {
	return net.JoinHostPort(c.Host, strconv.FormatUint(uint64(c.Port), 10))
}

// LoadConfig validates only explicit lookups. It has no ambient environment,
// file, or framework source and performs no logging.
func LoadConfig(lookup func(string) (string, bool)) (Config, error) {
	if lookup == nil {
		return Config{}, ErrInvalidConfig
	}
	if !validAppKey(lookup) {
		return Config{}, ErrInvalidConfig
	}
	if debug, ok := lookup("APP_DEBUG"); ok && debug != "false" {
		return Config{}, ErrInvalidConfig
	}
	host, ok := serverHost(lookup)
	if !ok {
		return Config{}, ErrInvalidConfig
	}
	port, ok := serverPort(lookup)
	if !ok {
		return Config{}, ErrInvalidConfig
	}
	return Config{Host: host, Port: port}, nil
}

func validAppKey(lookup func(string) (string, bool)) bool {
	value, ok := lookup("APP_KEY")
	if !ok || len(value) <= len(appKeyPrefix) || value[:len(appKeyPrefix)] != appKeyPrefix {
		return false
	}
	encoded := value[len(appKeyPrefix):]
	for i := 0; i < len(encoded); i++ {
		switch encoded[i] {
		case ' ', '\t', '\r', '\n', '\v', '\f':
			return false
		}
	}
	decoded, err := base64.StdEncoding.Strict().DecodeString(encoded)
	if err != nil || len(decoded) != 32 {
		return false
	}
	defer func() { clear(decoded) }()
	if base64.StdEncoding.EncodeToString(decoded) != encoded {
		return false
	}
	var bits byte
	for _, b := range decoded {
		bits |= b
	}
	return bits != 0
}

func serverHost(lookup func(string) (string, bool)) (string, bool) {
	value, ok := lookup("SERVER_HOST")
	if !ok {
		return defaultServerHost, true
	}
	addr, err := netip.ParseAddr(value)
	if err != nil || addr.Zone() != "" || !addr.IsLoopback() {
		return "", false
	}
	return addr.String(), true
}

func serverPort(lookup func(string) (string, bool)) (uint16, bool) {
	value, ok := lookup("SERVER_PORT")
	if !ok {
		return defaultServerPort, true
	}
	if value == "" || (len(value) > 1 && value[0] == '0') {
		return 0, false
	}
	for i := 0; i < len(value); i++ {
		if value[i] < '0' || value[i] > '9' {
			return 0, false
		}
	}
	port, err := strconv.ParseUint(value, 10, 16)
	if err != nil || port == 0 || strconv.FormatUint(port, 10) != value {
		return 0, false
	}
	return uint16(port), true
}
