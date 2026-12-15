package main

// reorderArrays is the json profile's change to the document: every object's
// member "k" set to k (added, or over the value there), and every array, at
// every depth, reversed and then rotated right by k places (k modulo its
// length). With k = 1, [a, b, c, d] becomes [a, d, c, b].
func reorderArrays(v any, k int64) any {
	switch t := v.(type) {
	case []any:
		n := len(t)
		r := 0
		if n > 0 {
			r = int(k % int64(n))
		}
		out := make([]any, n)
		for j := 0; j < n; j++ {
			// reversed, then its last r moved to the front
			from := j - r
			if j < r {
				from = n - r + j
			}
			out[j] = reorderArrays(t[n-1-from], k)
		}
		return out
	case map[string]any:
		for key, x := range t {
			t[key] = reorderArrays(x, k)
		}
		t["k"] = k
	}
	return v
}
