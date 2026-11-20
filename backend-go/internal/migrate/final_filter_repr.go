package migrate

import (
	"bytes"
	"encoding/json"
	"strconv"
	"strings"
)

// Decode JSON with ordered object entries, matching Python repr for nested
// values in the legacy converter (not JSON serialization or Go's map format).
func pythonJSONRepr(raw []byte) string {
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	var parse func() string
	parse = func() string {
		token, e := d.Token()
		if e != nil {
			return ""
		}
		switch v := token.(type) {
		case nil:
			return "None"
		case bool:
			if v {
				return "True"
			}
			return "False"
		case string:
			quote := "'"
			if strings.Contains(v, "'") && !strings.Contains(v, `"`) {
				quote = `"`
			}
			s := strings.ReplaceAll(v, `\`, `\\`)
			s = strings.ReplaceAll(s, quote, `\`+quote)
			s = strings.ReplaceAll(s, "\n", `\n`)
			s = strings.ReplaceAll(s, "\r", `\r`)
			s = strings.ReplaceAll(s, "\t", `\t`)
			return quote + s + quote
		case json.Number:
			s := string(v)
			if strings.ContainsAny(s, ".eE") {
				f, e := strconv.ParseFloat(s, 64)
				if e == nil {
					s = strconv.FormatFloat(f, 'g', -1, 64)
					if !strings.ContainsAny(s, ".e") {
						s += ".0"
					}
				}
			}
			return s
		case json.Delim:
			parts := []string{}
			if v == '[' {
				for d.More() {
					parts = append(parts, parse())
				}
				_, _ = d.Token()
				return "[" + strings.Join(parts, ", ") + "]"
			}
			if v == '{' {
				for d.More() {
					key := parse()
					value := parse()
					parts = append(parts, key+": "+value)
				}
				_, _ = d.Token()
				return "{" + strings.Join(parts, ", ") + "}"
			}
		}
		return ""
	}
	return parse()
}
