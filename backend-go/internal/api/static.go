package api

import (
	"bytes"
	"compress/gzip"
	"os"
	"path"
	"strconv"
	"strings"
	"sync"
)

// compressibleExtensions lists the text formats a browser accepts as gzip.
var compressibleExtensions = map[string]bool{
	".js": true, ".mjs": true, ".css": true, ".svg": true, ".json": true,
	".html": true, ".map": true, ".webmanifest": true, ".txt": true, ".xml": true,
}

func compressible(name string) bool { return compressibleExtensions[path.Ext(name)] }

const (
	// immutableAssets lets a browser keep the hashed /assets files for good.
	immutableAssets = "public, max-age=31536000, immutable"
	// revalidateEntry keeps the HTML entry fresh, so an upgrade is picked up.
	revalidateEntry = "no-cache"
)

// staticCacheControl returns the Cache-Control value of a built file, or ""
// when the default policy applies. Vite hashes /assets names, so those files
// never change.
func staticCacheControl(name string) string {
	switch {
	case strings.HasPrefix(name, "/assets/"):
		return immutableAssets
	case name == "/index.html":
		return revalidateEntry
	}
	return ""
}

// acceptsGzip reports whether an Accept-Encoding header allows gzip.
func acceptsGzip(header string) bool {
	wildcard := false
	for _, part := range strings.Split(header, ",") {
		coding, params, _ := strings.Cut(strings.TrimSpace(part), ";")
		allowed := true
		for _, param := range strings.Split(params, ";") {
			if name, value, _ := strings.Cut(strings.TrimSpace(param), "="); strings.EqualFold(name, "q") {
				weight, err := strconv.ParseFloat(strings.TrimSpace(value), 64)
				allowed = err == nil && weight > 0
			}
		}
		if strings.EqualFold(coding, "gzip") {
			return allowed
		}
		if coding == "*" {
			wildcard = allowed
		}
	}
	return wildcard
}

// gzipCache keeps the gzip body of each response it has encoded. Build
// artifacts and the embedded OpenAPI document do not change while the process
// runs, so an entry is reused until its identity changes.
type gzipCache struct {
	mu      sync.Mutex
	entries map[string]gzipEntry
}

type gzipEntry struct {
	identity string
	body     []byte
}

func newGzipCache() *gzipCache { return &gzipCache{entries: map[string]gzipEntry{}} }

// body returns the gzip encoding of load(), compressing it when key is unknown
// or its identity changed.
func (c *gzipCache) body(key, identity string, load func() ([]byte, error)) ([]byte, error) {
	c.mu.Lock()
	entry, ok := c.entries[key]
	c.mu.Unlock()
	if ok && entry.identity == identity {
		return entry.body, nil
	}
	raw, err := load()
	if err != nil {
		return nil, err
	}
	var buffer bytes.Buffer
	writer, err := gzip.NewWriterLevel(&buffer, gzip.BestCompression)
	if err != nil {
		return nil, err
	}
	if _, err = writer.Write(raw); err != nil {
		return nil, err
	}
	if err = writer.Close(); err != nil {
		return nil, err
	}
	body := buffer.Bytes()
	c.mu.Lock()
	c.entries[key] = gzipEntry{identity: identity, body: body}
	c.mu.Unlock()
	return body, nil
}

// fileIdentity changes whenever the file content was replaced.
func fileIdentity(info os.FileInfo) string {
	return strconv.FormatInt(info.Size(), 10) + ":" + strconv.FormatInt(info.ModTime().UnixNano(), 10)
}
