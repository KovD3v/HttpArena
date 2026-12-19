package main

import (
	"strconv"
	"time"

	"github.com/gofiber/fiber/v3"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: churn's costly request. Keeps the goroutine busy for us microseconds
// of the monotonic clock, where every handler runs; what isn't a number falls to -1.
func spin(c fiber.Ctx) error {
	us := fiber.Params[int](c, "us", -1)
	if us < 0 || us > maxSpinMicros {
		return c.SendStatus(fiber.StatusBadRequest)
	}
	end := time.Now().Add(time.Duration(us) * time.Microsecond)
	for time.Now().Before(end) {
	}
	return c.SendString(strconv.Itoa(us))
}
