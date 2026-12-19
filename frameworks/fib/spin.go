package main

import (
	stdhttp "net/http"
	"strconv"
	"time"

	fibhttp "github.com/lesismal/fib/http"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: churn's costly request. Keeps fib's worker busy for us microseconds of
// the monotonic clock, where every handler runs (not handed off through Context.Async).
func spin(c *fibhttp.Context) {
	us, err := strconv.Atoi(c.Param("us"))
	if err != nil || us < 0 || us > maxSpinMicros {
		c.Respond(stdhttp.StatusBadRequest, textPlain, nil)
		return
	}
	end := time.Now().Add(time.Duration(us) * time.Microsecond)
	for time.Now().Before(end) {
	}
	c.Respond(stdhttp.StatusOK, textPlain, strconv.AppendInt(nil, int64(us), 10))
}
