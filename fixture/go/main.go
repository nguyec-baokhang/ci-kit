package main

import (
	"errors"
	"fmt"
	"strings"
)

// Greet returns a deterministic greeting or an error when name is blank.
func Greet(name string) (string, error) {
	cleaned := strings.TrimSpace(name)
	if cleaned == "" {
		return "", errors.New("name must not be empty")
	}
	return fmt.Sprintf("hello, %s", cleaned), nil
}

func main() {
	msg, err := Greet("ci-kit")
	if err != nil {
		panic(err)
	}
	fmt.Println(msg)
}
