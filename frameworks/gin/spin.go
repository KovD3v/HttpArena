package main

import (
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: the costly request of the churn profile. The handler keeps
// its goroutine busy for us microseconds of the monotonic clock, then answers
// the number. It runs where every other handler runs and neither sleeps nor
// yields: the profile measures where CPU-heavy requests land, so this one has
// to cost the CPU it names. strconv.Atoi reads us in decimal, so /spin/0050
// is 50.
func spin(c *gin.Context) {
	us, err := strconv.Atoi(c.Param("us"))
	if err != nil || us < 0 || us > maxSpinMicros {
		c.Status(http.StatusBadRequest)
		return
	}
	end := time.Now().Add(time.Duration(us) * time.Microsecond)
	for time.Now().Before(end) {
	}
	c.String(http.StatusOK, strconv.Itoa(us))
}
