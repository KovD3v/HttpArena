package main

import (
	"errors"
	"strings"
)

// patchOp is one operation of the json profile's patch.
type patchOp struct {
	Op    string `json:"op"`
	Path  string `json:"path"`
	Value any    `json:"value"`
}

var errPatch = errors.New("the patch does not apply")

// applyPatch is the json profile's patch: RFC 6902's add, remove and replace,
// applied to doc in order, each path a JSON Pointer (RFC 6901) read on the
// document the operations before it left. It returns the document: putting an
// element into a slice, or taking one out, makes a new slice, which its parent
// has to hold.
func applyPatch(doc any, ops []patchOp) (any, error) {
	for _, op := range ops {
		if !strings.HasPrefix(op.Path, "/") {
			return nil, errPatch
		}
		tokens := strings.Split(op.Path[1:], "/")
		for i, t := range tokens {
			// "~1" is "/" and "~0" is "~", read in that order: "~01" is "~1"
			tokens[i] = strings.ReplaceAll(strings.ReplaceAll(t, "~1", "/"), "~0", "~")
		}
		var err error
		if doc, err = patchAt(doc, tokens, op); err != nil {
			return nil, err
		}
	}
	return doc, nil
}

// patchAt applies op at tokens under node, and returns node or the slice that
// takes its place.
func patchAt(node any, tokens []string, op patchOp) (any, error) {
	key := tokens[0]
	if len(tokens) > 1 {
		switch t := node.(type) {
		case map[string]any:
			child, ok := t[key]
			if !ok {
				return nil, errPatch
			}
			child, err := patchAt(child, tokens[1:], op)
			if err != nil {
				return nil, err
			}
			t[key] = child
			return t, nil
		case []any:
			i, ok := index(key, len(t))
			if !ok {
				return nil, errPatch
			}
			child, err := patchAt(t[i], tokens[1:], op)
			if err != nil {
				return nil, err
			}
			t[i] = child
			return t, nil
		}
		return nil, errPatch
	}
	switch t := node.(type) {
	case map[string]any:
		_, ok := t[key]
		switch {
		case op.Op == "add", op.Op == "replace" && ok:
			t[key] = op.Value
		case op.Op == "remove" && ok:
			delete(t, key)
		default:
			return nil, errPatch
		}
		return t, nil
	case []any:
		switch op.Op {
		case "add":
			i, ok := len(t), key == "-"
			if !ok {
				if i, ok = index(key, len(t)+1); !ok {
					return nil, errPatch
				}
			}
			t = append(t, nil)
			copy(t[i+1:], t[i:])
			t[i] = op.Value
			return t, nil
		case "remove":
			i, ok := index(key, len(t))
			if !ok {
				return nil, errPatch
			}
			return append(t[:i], t[i+1:]...), nil
		case "replace":
			i, ok := index(key, len(t))
			if !ok {
				return nil, errPatch
			}
			t[i] = op.Value
			return t, nil
		}
	}
	return nil, errPatch
}

// index reads an array index: digits, without a leading zero, below n.
func index(token string, n int) (int, bool) {
	if token == "" || len(token) > 9 || len(token) > 1 && token[0] == '0' {
		return 0, false
	}
	i := 0
	for _, c := range []byte(token) {
		if c < '0' || c > '9' {
			return 0, false
		}
		i = i*10 + int(c-'0')
	}
	return i, i < n
}
