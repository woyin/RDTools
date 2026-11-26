package rql

import (
	"fmt"
	"regexp"
	"strings"
	"unicode"
)

// Error carries a message and a 0-based position in the query text.
type Error struct {
	Message  string
	Position int
}

// Error formats the query error with its source position.
func (e *Error) Error() string { return fmt.Sprintf("%s (位置 %d)", e.Message, e.Position) }

func newError(message string, position int) *Error {
	return &Error{Message: message, Position: position}
}

// pyRepr renders a value the way Python's repr() does for short strings.
func pyRepr(value string) string {
	if strings.Contains(value, "'") {
		return "\"" + value + "\""
	}
	return "'" + value + "'"
}

// TokenKind lists the token classes the lexer emits.
type TokenKind string

const (
	TokenIdent    TokenKind = "ident"
	TokenNumber   TokenKind = "number"
	TokenString   TokenKind = "string"
	TokenDuration TokenKind = "duration"
	TokenOp       TokenKind = "op"
	TokenLparen   TokenKind = "lparen"
	TokenRparen   TokenKind = "rparen"
	TokenComma    TokenKind = "comma"
)

// Token is one lexical unit plus its 0-based rune position.
type Token struct {
	Kind     TokenKind
	Value    string
	Position int
}

var (
	identPattern    = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.]*`)
	numberPattern   = regexp.MustCompile(`^[0-9]+(?:\.[0-9]+)?`)
	durationPattern = regexp.MustCompile(`^[+-]?[0-9]+d`)
	operators       = []string{"!~", "!=", ">=", "<=", "=", "~", ">", "<"}
)

var punctuation = map[rune]TokenKind{
	'(': TokenLparen,
	')': TokenRparen,
	',': TokenComma,
}

// Tokenize scans the whole text, raising *Error on an unexpected character.
func Tokenize(text string) ([]Token, error) {
	runes := []rune(text)
	tokens := []Token{}
	position := 0
	for position < len(runes) {
		token, consumed, err := nextToken(runes, position)
		if err != nil {
			return nil, err
		}
		if consumed == 0 {
			break
		}
		if token != nil {
			tokens = append(tokens, *token)
		}
		position += consumed
	}
	return tokens, nil
}

// nextToken emits the token at the cursor, or skips one space rune.
func nextToken(runes []rune, position int) (*Token, int, error) {
	ch := runes[position]
	if unicode.IsSpace(ch) {
		return nil, 1, nil
	}
	if kind, ok := punctuation[ch]; ok {
		return &Token{Kind: kind, Value: string(ch), Position: position}, 1, nil
	}
	if ch == '\'' || ch == '"' {
		return stringToken(runes, position, ch)
	}
	if token, consumed := valueToken(runes, position); token != nil {
		return token, consumed, nil
	}
	if token, consumed := operatorToken(runes, position); token != nil {
		return token, consumed, nil
	}
	return nil, 0, newError("无法识别的字符 "+pyRepr(string(ch)), position)
}

func stringToken(runes []rune, position int, quote rune) (*Token, int, error) {
	for cursor := position + 1; cursor < len(runes); cursor++ {
		if runes[cursor] == quote {
			return &Token{Kind: TokenString, Value: string(runes[position+1 : cursor]), Position: position},
				cursor + 1 - position, nil
		}
	}
	return nil, 0, newError("字符串缺少结束引号", position)
}

func valueToken(runes []rune, position int) (*Token, int) {
	remaining := string(runes[position:])
	for _, candidate := range []struct {
		pattern *regexp.Regexp
		kind    TokenKind
	}{{durationPattern, TokenDuration}, {numberPattern, TokenNumber}, {identPattern, TokenIdent}} {
		match := candidate.pattern.FindString(remaining)
		if match == "" {
			continue
		}
		return &Token{Kind: candidate.kind, Value: match, Position: position},
			len([]rune(match))
	}
	return nil, 0
}

func operatorToken(runes []rune, position int) (*Token, int) {
	remaining := string(runes[position:])
	for _, operator := range operators {
		if len(remaining) >= len(operator) && remaining[:len(operator)] == operator {
			return &Token{Kind: TokenOp, Value: operator, Position: position}, len(operator)
		}
	}
	return nil, 0
}
