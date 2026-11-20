package api

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"fmt"
	"strconv"
	"strings"
)

func reportsWorkbook(title string, rows []map[string]any) ([]byte, error) {
	escape := func(text string) string { var b bytes.Buffer; _ = xml.EscapeText(&b, []byte(text)); return b.String() }
	sheetName := []rune(title)
	if len(sheetName) > 31 {
		sheetName = sheetName[:31]
	}
	name := string(sheetName)
	if name == "" {
		name = "Report"
	}
	for _, c := range []string{"[", "]", ":", "*", "?", "/", "\\"} {
		name = strings.ReplaceAll(name, c, "_")
	}
	var sheet strings.Builder
	sheet.WriteString(`<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>`)
	all := append([]map[string]any{{"field": "Field", "value": "Value"}}, rows...)
	for i, row := range all {
		sheet.WriteString(fmt.Sprintf(`<row r="%d">`, i+1))
		for col, key := range []string{"field", "value"} {
			ref := string(rune('A'+col)) + strconv.Itoa(i+1)
			value := row[key]
			numeric := false
			switch value.(type) {
			case int, int32, int64, float32, float64:
				numeric = true
			}
			if numeric {
				sheet.WriteString(`<c r="` + ref + `"><v>` + escape(fmt.Sprint(value)) + `</v></c>`)
			} else {
				sheet.WriteString(`<c r="` + ref + `" t="inlineStr"><is><t xml:space="preserve">` + escape(fmt.Sprint(value)) + `</t></is></c>`)
			}
		}
		sheet.WriteString(`</row>`)
	}
	sheet.WriteString(`</sheetData></worksheet>`)
	files := []struct{ name, text string }{{"[Content_Types].xml", `<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>`}, {"_rels/.rels", `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`}, {"xl/workbook.xml", `<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="` + escape(name) + `" sheetId="1" r:id="rId1"/></sheets></workbook>`}, {"xl/_rels/workbook.xml.rels", `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>`}, {"xl/worksheets/sheet1.xml", sheet.String()}}
	var output bytes.Buffer
	archive := zip.NewWriter(&output)
	for _, file := range files {
		entry, err := archive.Create(file.name)
		if err != nil {
			return nil, err
		}
		if _, err = entry.Write([]byte(file.text)); err != nil {
			return nil, err
		}
	}
	if err := archive.Close(); err != nil {
		return nil, err
	}
	return output.Bytes(), nil
}
