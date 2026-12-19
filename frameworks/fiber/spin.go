package main

import (
	"strconv"
	"time"

	"github.com/gofiber/fiber/v3"
)

// maxSpinMicros is the longest spin a request may ask for: one second.
const maxSpinMicros = 1_000_000

// GET /spin/{us}: the costly request of the churn profile. The handler keeps
// its goroutine busy for us microseconds of the monotonic clock, then answers
// the number. It runs where every other handler runs and neither sleeps nor
// yields: the profile measures where CPU-heavy requests land, so this one has
// to cost the CPU it names. fiber.Params[int] reads us in decimal, so
// /spin/0050 is 50, and anything that is not a number falls to -1.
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
