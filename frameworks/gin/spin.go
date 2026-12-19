package main

import (
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: churn's costly request. Keeps the goroutine busy for us microseconds
// of the monotonic clock, where every handler runs, then answers us.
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
