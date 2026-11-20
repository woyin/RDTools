package store

import "testing"

// TestDecisionHashMatchesPythonCanonicalJSON pins the replay digest to the text
// Python builds with json.dumps(sort_keys=True, ensure_ascii=False). The
// expectations were computed with Python itself, including a note that carries
// a quote, a backslash, a newline, a tab and a control character, so an escape
// difference cannot slip through on simple corpus text alone.
func TestDecisionHashMatchesPythonCanonicalJSON(t *testing.T) {
	cases := []struct {
		name     string
		input    DecisionInput
		expected string
	}{
		{
			name: "plain chinese note",
			input: DecisionInput{
				Decision:         "accept",
				ExpectedRevision: 3,
				Note:             stringPointer("只采纳标题"),
				SelectedFields:   []string{"description", "title"},
			},
			// Computed by Python with the already sorted list (sorted() runs before
			// the digest), i.e. ["description", "title"].
			expected: "70ddfa7d65a6ed0895233ce2e47231a9fc87c835020a5a5338a842800b1b15b0",
		},
		{
			name: "quote backslash and control characters",
			input: DecisionInput{
				Decision:         "reject",
				ExpectedRevision: 1,
				Note:             stringPointer("引号\" 反斜杠\\ 换行\n 制表\t 控制\u0007"),
				SelectedFields:   nil,
			},
			expected: "0630a5680003f434b2f35ab947c907f4ee8d4ec910619600ce30afb1d0b4601a",
		},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			got := decisionHash("11111111-1111-4111-8111-111111111111", testCase.input)
			if got != testCase.expected {
				t.Fatalf("decisionHash = %s, want %s", got, testCase.expected)
			}
		})
	}
}

func stringPointer(value string) *string {
	return &value
}
