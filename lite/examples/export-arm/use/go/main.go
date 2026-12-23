package main

import (
	"fmt"

	"arm_limits"
)

func main() {
	if arm_limits.IsProved() {
		fmt.Println("PROVED")
	} else {
		fmt.Println("UNPROVED")
	}
	limits := arm_limits.Limits{Low: 100, High: 900, MaxStep: 150}

	// Whatever the target is, the joint slows down and stops at its limit.
	path := []uint32{500}
	for {
		now := path[len(path)-1]
		after, _ := arm_limits.NextPosition(limits, now, 4_000_000_000)
		if after == now {
			break
		}
		path = append(path, after)
	}
	fmt.Println(path)
	fmt.Println(arm_limits.AllInside(limits, path), arm_limits.AllInside(limits, []uint32{100, 901}))
	fmt.Println(arm_limits.NextPosition(limits, 99, 500)) // it starts outside, so there is no safe step
}
