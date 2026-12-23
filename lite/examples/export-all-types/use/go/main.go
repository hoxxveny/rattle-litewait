// Calls every kind of function of all_types with boundary values, bad inputs, 100,000 calls and goroutines.
package main

import (
	"errors"
	"fmt"
	"math"
	"os"
	"reflect"
	"runtime"
	"strings"
	"sync"

	t "all_types"
)

func check(holds bool, what ...any) {
	if !holds {
		panic(fmt.Sprint("wrong: ", fmt.Sprint(what...)))
	}
}

func same[T any](got, want T) { check(reflect.DeepEqual(got, want), got, " and not ", want) }

func number[T any](echo func(T) T, copied func([]T) []T, low, high T) {
	same([]T{echo(low), echo(high)}, []T{low, high})
	var values []T
	for i := 0; i < 400; i++ { // more than the first try has room for
		values = append(values, low, high)
	}
	same(copied(values), values)
	check(len(copied(nil)) == 0)
}

func text(it string) string {
	back, err := t.SameText(it)
	check(err == nil, err)
	return back
}

func work(count int32) {
	for i := int32(0); i < count; i++ {
		numbers, good, err := t.SortOut([]int32{i, -i}, true)
		check(err == nil && numbers[0] == i && numbers[1] == -i && good == "good")
		it := fmt.Sprint("text ", i)
		check(text(it) == it)
	}
}

func resident() int {
	runtime.GC()
	bytes, err := os.ReadFile("/proc/self/statm")
	check(err == nil)
	var size, pages int
	fmt.Sscan(string(bytes), &size, &pages)
	return pages * 4
}

func main() {
	same(t.IsProved(), os.Args[1] == "PROVED")
	number(t.EchoU8, t.CopyU8, 0, math.MaxUint8)
	number(t.EchoU16, t.CopyU16, 0, math.MaxUint16)
	number(t.EchoU32, t.CopyU32, 0, math.MaxUint32)
	number(t.EchoU64, t.CopyU64, 0, math.MaxUint64)
	number(t.EchoUsize, t.CopyUsize, 0, math.MaxUint)
	number(t.EchoI8, t.CopyI8, math.MinInt8, math.MaxInt8)
	number(t.EchoI16, t.CopyI16, math.MinInt16, math.MaxInt16)
	number(t.EchoI32, t.CopyI32, math.MinInt32, math.MaxInt32)
	number(t.EchoI64, t.CopyI64, math.MinInt64, math.MaxInt64)
	number(t.EchoIsize, t.CopyIsize, math.MinInt, math.MaxInt)
	number(t.EchoF32, t.CopyF32, -math.MaxFloat32, math.MaxFloat32)
	number(t.EchoF64, t.CopyF64, math.Inf(-1), math.MaxFloat64)
	check(math.IsNaN(t.EchoF64(math.NaN())) && t.EchoBool(true) && !t.EchoBool(false))

	for _, it := range []string{"", "héllo \x00 😀", strings.Repeat("x", 5000)} {
		same(text(it), it)
	}
	_, err := t.SameText("\xff")
	check(errors.Is(err, t.ErrArgument))
	characters, items, err := t.Sizes("héllo", []uint16{1, 2, 3})
	check(characters == 6 && items == 3 && err == nil)
	_, _, err = t.SortOut([]int32{3, -4}, false)
	var problem *t.Rejected[t.SortOutError]
	check(errors.As(err, &problem) && !problem.Err.Item0)
	same(problem.Err.Item1, []int32{3, -4})
	check(t.OnlyPositive(1) == nil && t.OnlyPositive(0) != nil)
	half, isFinite := t.Finite(2.5)
	check(half == 2.5 && isFinite)
	_, isFinite = t.Finite(math.NaN())
	check(!isFinite && t.Delete(1, 2, 3) == 2 && t.MustNotBeZero(9) == 9)
	t.Nothing()
	made, err := t.Describe(t.Part{Look: t.LookBright, Weight: 1.5, Offset: math.MinInt16}, t.LookPlain, "note")
	check(err == nil)
	same(made, t.Description{Look: t.LookPlain, Offset: math.MinInt16, Words: "note", Weights: []float64{1.5}})
	_, err = t.Describe(t.Part{Look: 2}, t.LookPlain, "note")
	check(errors.Is(err, t.ErrArgument))

	work(50000)
	before := resident()
	work(100000)
	grown := resident() - before
	check(grown < 8000, grown, " KiB more")
	for round := 0; round < 100; round++ {
		var all sync.WaitGroup
		for i := 0; i < 8; i++ {
			all.Add(1)
			go func() {
				defer all.Done()
				// A locked goroutine that ends takes its thread with it, and the thread gives its memory back.
				runtime.LockOSThread()
				work(50)
			}()
		}
		all.Wait()
	}
	after := resident() - before
	check(after < 16000, after, " KiB after the threads")
	fmt.Printf("go ok, %d KiB more after 100,000 loops, %d KiB after 800 threads\n", grown, after)
}
