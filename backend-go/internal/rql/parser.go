package rql

import "strings"

var keywords = map[string]bool{
	"AND": true, "OR": true, "NOT": true, "IN": true, "IS": true, "EMPTY": true,
	"ORDER": true, "BY": true, "ASC": true, "DESC": true,
}

// Function is a value-level function call such as currentUser() or startOfDay(-7d).
type Function struct {
	Name     string
	Args     []Value
	Position int
}

// Value is one comparison value: a string, a number (as written) or a function.
type Value struct {
	Text     string
	Function *Function
}

// String returns the display form of an RQL value.
func (v Value) String() string {
	if v.Function != nil {
		return v.Function.Name + "()"
	}
	return v.Text
}

// Comparison is a field comparison such as `status = done`.
type Comparison struct {
	Field    string
	Op       string
	Values   []Value
	Position int
}

// And / Or / Not are the boolean nodes.
type And struct {
	Parts    []Node
	Position int
}

// Or is a disjunction of parts.
type Or struct {
	Parts    []Node
	Position int
}

// Not negates one part.
type Not struct {
	Part     Node
	Position int
}

// Node is any boolean expression node.
type Node interface{ nodePosition() int }

func (c Comparison) nodePosition() int { return c.Position }
func (a And) nodePosition() int        { return a.Position }
func (o Or) nodePosition() int         { return o.Position }
func (n Not) nodePosition() int        { return n.Position }

// OrderItem is one ORDER BY target.
type OrderItem struct {
	Field    string
	Desc     bool
	Position int
}

// Query is the parsed form: an optional WHERE tree plus ORDER BY items.
type Query struct {
	Where Node
	Order []OrderItem
}

type parser struct {
	text   string
	runes  int
	tokens []Token
	pos    int
	fields map[string]bool
}

// Parse turns an RQL string into a Query, or returns *Error with a position.
func Parse(text string) (*Query, error) {
	tokens, err := Tokenize(text)
	if err != nil {
		return nil, err
	}
	p := &parser{text: text, runes: len([]rune(text)), tokens: tokens, fields: fieldSet()}
	return p.parse()
}

func (p *parser) peek(offset int) *Token {
	index := p.pos + offset
	if index >= len(p.tokens) {
		return nil
	}
	return &p.tokens[index]
}

func isKeyword(token *Token, word string) bool {
	return token != nil && token.Kind == TokenIdent && strings.ToUpper(token.Value) == word
}

func (p *parser) errorAt(message string, token *Token) error {
	position := p.runes
	if token != nil {
		position = token.Position
	}
	return newError(message, position)
}

func (p *parser) next() (*Token, error) {
	token := p.peek(0)
	if token == nil {
		return nil, newError("查询意外结束", p.runes)
	}
	p.pos++
	return token, nil
}

func (p *parser) expectKeyword(word string) error {
	token := p.peek(0)
	if !isKeyword(token, word) {
		return p.errorAt("期望关键字 "+word, token)
	}
	p.pos++
	return nil
}

func (p *parser) parse() (*Query, error) {
	if len(p.tokens) == 0 {
		return nil, newError("查询为空", 0)
	}
	where, err := p.parseOr()
	if err != nil {
		return nil, err
	}
	order := []OrderItem{}
	if isKeyword(p.peek(0), "ORDER") {
		p.pos++
		if err := p.expectKeyword("BY"); err != nil {
			return nil, err
		}
		item, err := p.parseOrderItem()
		if err != nil {
			return nil, err
		}
		order = append(order, item)
		for p.peek(0) != nil && p.peek(0).Kind == TokenComma {
			p.pos++
			item, err := p.parseOrderItem()
			if err != nil {
				return nil, err
			}
			order = append(order, item)
		}
	}
	if trailing := p.peek(0); trailing != nil {
		return nil, p.errorAt("查询末尾有多余内容", trailing)
	}
	return &Query{Where: where, Order: order}, nil
}

func (p *parser) parseOrderItem() (OrderItem, error) {
	token, err := p.next()
	if err != nil {
		return OrderItem{}, err
	}
	if token.Kind != TokenIdent || !p.fields[token.Value] {
		return OrderItem{}, p.errorAt("未知字段 "+token.Value, token)
	}
	item := OrderItem{Field: token.Value, Position: token.Position}
	if isKeyword(p.peek(0), "ASC") {
		p.pos++
	} else if isKeyword(p.peek(0), "DESC") {
		p.pos++
		item.Desc = true
	}
	return item, nil
}

func (p *parser) parseOr() (Node, error) {
	first, err := p.parseAnd()
	if err != nil {
		return nil, err
	}
	parts := []Node{first}
	for isKeyword(p.peek(0), "OR") {
		p.pos++
		part, err := p.parseAnd()
		if err != nil {
			return nil, err
		}
		parts = append(parts, part)
	}
	if len(parts) == 1 {
		return parts[0], nil
	}
	return Or{Parts: parts, Position: first.nodePosition()}, nil
}

func (p *parser) parseAnd() (Node, error) {
	first, err := p.parseNot()
	if err != nil {
		return nil, err
	}
	parts := []Node{first}
	for isKeyword(p.peek(0), "AND") {
		p.pos++
		part, err := p.parseNot()
		if err != nil {
			return nil, err
		}
		parts = append(parts, part)
	}
	if len(parts) == 1 {
		return parts[0], nil
	}
	return And{Parts: parts, Position: first.nodePosition()}, nil
}

func (p *parser) parseNot() (Node, error) {
	if isKeyword(p.peek(0), "NOT") {
		token := p.peek(0)
		p.pos++
		part, err := p.parseNot()
		if err != nil {
			return nil, err
		}
		return Not{Part: part, Position: token.Position}, nil
	}
	return p.parsePrimary()
}

func (p *parser) parsePrimary() (Node, error) {
	token := p.peek(0)
	if token == nil {
		return nil, newError("查询意外结束", p.runes)
	}
	if token.Kind == TokenLparen {
		p.pos++
		inner, err := p.parseOr()
		if err != nil {
			return nil, err
		}
		closing, err := p.next()
		if err != nil {
			return nil, err
		}
		if closing.Kind != TokenRparen {
			return nil, p.errorAt("缺少右括号", closing)
		}
		return inner, nil
	}
	if token.Kind != TokenIdent {
		return nil, p.errorAt("期望字段名，得到 "+token.Value, token)
	}
	if keywords[strings.ToUpper(token.Value)] {
		return nil, p.errorAt("期望字段名，得到关键字 "+token.Value, token)
	}
	if !p.fields[token.Value] {
		return nil, p.errorAt("未知字段 "+token.Value, token)
	}
	return p.parseComparison()
}

func (p *parser) parseComparison() (Node, error) {
	fieldToken, err := p.next()
	if err != nil {
		return nil, err
	}
	opToken := p.peek(0)
	if opToken == nil {
		return nil, newError("比较缺少运算符", p.runes)
	}
	if isKeyword(opToken, "IS") {
		return p.parseIsEmpty(fieldToken)
	}
	negate := false
	cursor := opToken
	if isKeyword(cursor, "NOT") {
		p.pos++
		negate = true
		cursor = p.peek(0)
	}
	if isKeyword(cursor, "IN") {
		return p.parseInList(fieldToken, negate)
	}
	if negate {
		return nil, p.errorAt("NOT 后只允许 IN", cursor)
	}
	return p.parseOperator(fieldToken, opToken)
}

func (p *parser) parseIsEmpty(fieldToken *Token) (Node, error) {
	p.pos++
	nxt := p.peek(0)
	if isKeyword(nxt, "NOT") {
		p.pos++
		emptyToken := p.peek(0)
		if !isKeyword(emptyToken, "EMPTY") {
			return nil, p.errorAt("期望 EMPTY", emptyToken)
		}
		p.pos++
		return Comparison{Field: fieldToken.Value, Op: "is_not_empty", Position: fieldToken.Position}, nil
	}
	if !isKeyword(nxt, "EMPTY") {
		return nil, p.errorAt("期望 EMPTY", nxt)
	}
	p.pos++
	return Comparison{Field: fieldToken.Value, Op: "is_empty", Position: fieldToken.Position}, nil
}

func (p *parser) parseInList(fieldToken *Token, negate bool) (Node, error) {
	p.pos++
	current := p.peek(0)
	follow := p.peek(1)
	op := "in"
	if negate {
		op = "not_in"
	}
	if current != nil && current.Kind == TokenIdent && follow != nil && follow.Kind == TokenLparen {
		value, err := p.parseValue()
		if err != nil {
			return nil, err
		}
		return Comparison{Field: fieldToken.Value, Op: op, Values: []Value{value}, Position: fieldToken.Position}, nil
	}
	lparen, err := p.next()
	if err != nil {
		return nil, err
	}
	if lparen.Kind != TokenLparen {
		return nil, p.errorAt("IN 后需要左括号", lparen)
	}
	first, err := p.parseValue()
	if err != nil {
		return nil, err
	}
	values := []Value{first}
	for p.peek(0) != nil && p.peek(0).Kind == TokenComma {
		p.pos++
		value, err := p.parseValue()
		if err != nil {
			return nil, err
		}
		values = append(values, value)
	}
	rparen, err := p.next()
	if err != nil {
		return nil, err
	}
	if rparen.Kind != TokenRparen {
		return nil, p.errorAt("IN 列表缺少右括号", rparen)
	}
	return Comparison{Field: fieldToken.Value, Op: op, Values: values, Position: fieldToken.Position}, nil
}

func (p *parser) parseOperator(fieldToken, opToken *Token) (Node, error) {
	if opToken.Kind != TokenOp {
		return nil, p.errorAt("比较缺少运算符", opToken)
	}
	p.pos++
	switch opToken.Value {
	case ">", ">=", "<", "<=", "=", "!=", "~", "!~":
		value, err := p.parseValue()
		if err != nil {
			return nil, err
		}
		return Comparison{Field: fieldToken.Value, Op: opToken.Value, Values: []Value{value}, Position: fieldToken.Position}, nil
	default:
		return nil, p.errorAt("不支持的运算符 "+opToken.Value, opToken)
	}
}

// parseValue consumes an RQL value and checks the syntax of any function call or typed literal.
func (p *parser) parseValue() (Value, error) {
	token, err := p.next()
	if err != nil {
		return Value{}, err
	}
	if token.Kind == TokenString || token.Kind == TokenDuration || token.Kind == TokenNumber {
		return Value{Text: token.Value}, nil
	}
	if token.Kind != TokenIdent {
		return Value{}, p.errorAt("期望值，得到 "+token.Value, token)
	}
	if nxt := p.peek(0); nxt != nil && nxt.Kind == TokenLparen {
		p.pos++
		args := []Value{}
		if inner := p.peek(0); inner != nil && inner.Kind != TokenRparen {
			first, err := p.parseValue()
			if err != nil {
				return Value{}, err
			}
			args = append(args, first)
			for p.peek(0) != nil && p.peek(0).Kind == TokenComma {
				p.pos++
				value, err := p.parseValue()
				if err != nil {
					return Value{}, err
				}
				args = append(args, value)
			}
		}
		closing, err := p.next()
		if err != nil {
			return Value{}, err
		}
		if closing.Kind != TokenRparen {
			return Value{}, p.errorAt("函数缺少右括号", closing)
		}
		return Value{Function: &Function{
			Name:     strings.ToLower(token.Value),
			Args:     args,
			Position: token.Position,
		}}, nil
	}
	if keywords[strings.ToUpper(token.Value)] {
		return Value{}, p.errorAt("期望值，得到关键字 "+token.Value, token)
	}
	return Value{Text: token.Value}, nil
}
