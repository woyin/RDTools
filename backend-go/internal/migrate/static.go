package migrate

import "embed"

// Only reviewed, unconditional historical operations belong in this registry.
//
//go:embed sql/*.sql
var historicalSQL embed.FS

func init() {
	for _, id := range []string{"20260501_0001", "20260502_0002", "20260520_0003", "856990c6b901", "a9fc4f038938", "bc1a2e4f5678", "cd3b5f67890a", "20260619_0008", "20260619_0009", "20260628_0010", "ef4a7b890123", "20260704_0011", "20260707_0012", "20260707_0013", "20260713_0015", "20260812_0022", "20260902_0023", "d072d200fff8", "2c842cd56f54", "4456bc8f455b", "07515559aad5", "956d968d2bf6", "9506556d8ed5", "0834669afbeb", "95eb5776163b", "f795d67bd431", "ca7758022051", "a07d15bd8a78", "b59503809e3b", "7c88e99a1b2c", "8d99f01b3a4d", "9e00a12c4b5e", "a7b3c9d1e5f2", "b8c4d0e2f6a3", "e19a42cf730b", "20260928_0001", "20260928_0003", "20260928_0004", "20260928_0005", "20260928_0006", "20260928_0007"} {
		up, e := historicalSQL.ReadFile("sql/" + id + ".up.sql")
		if e != nil {
			panic(e)
		}
		down, e := historicalSQL.ReadFile("sql/" + id + ".down.sql")
		if e != nil {
			panic(e)
		}
		if _, exists := steps[id]; exists {
			panic("duplicate historical implementation: " + id)
		}
		steps[id] = sqlStep(string(up), string(down))
	}
}
