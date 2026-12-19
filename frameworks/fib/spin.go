package main

import (
	stdhttp "net/http"
	"strconv"
	"time"

	fibhttp "github.com/lesismal/fib/http"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: the costly request of the churn profile. The handler keeps
// fib's worker busy for us microseconds of the monotonic clock, then answers
// the number. It runs where every other handler runs and neither sleeps nor
// yields: the profile measures where CPU-heavy requests land, so this one has
// to cost the CPU it names. Unlike delay, it is not handed off through
// Context.Async. strconv.Atoi reads us in decimal, so /spin/0050 is 50.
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
