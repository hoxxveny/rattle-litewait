package main

import (
	"errors"
	"fmt"
	"strings"

	"sensor_frame"
)

func main() {
	if sensor_frame.IsProved() {
		fmt.Println("PROVED")
	} else {
		fmt.Println("UNPROVED")
	}

	wire, _, err := sensor_frame.Build(sensor_frame.KindAlarm, []byte{7, 8, 9})
	if err != nil {
		panic(err)
	}
	fmt.Printf("%x\n", wire)

	frame, err := sensor_frame.Parse(append(append([]byte{}, wire...), "the next frame"...))
	if err != nil {
		panic(err)
	}
	fmt.Println(frame.Kind, strings.ReplaceAll(fmt.Sprint(frame.Payload), " ", ", "), frame.Size)

	cut := wire[:len(wire)-1]
	for _, bad := range [][]byte{nil, []byte("hello"), cut, append(append([]byte{}, cut...), 0)} {
		_, err := sensor_frame.Parse(bad)
		var problem *sensor_frame.Rejected[sensor_frame.Problem]
		if errors.As(err, &problem) {
			fmt.Println("refused:", problem.Err)
		}
	}
}
