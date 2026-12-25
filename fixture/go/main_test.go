package main

import "testing"

func TestGreet(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name    string
		input   string
		want    string
		wantErr bool
	}{
		{name: "valid", input: "ci-kit", want: "hello, ci-kit"},
		{name: "trimmed", input: "  go  ", want: "hello, go"},
		{name: "empty", input: "   ", wantErr: true},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			got, err := Greet(tc.input)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("Greet(%q) expected error, got nil", tc.input)
				}
				return
			}
			if err != nil {
				t.Fatalf("Greet(%q) unexpected error: %v", tc.input, err)
			}
			if got != tc.want {
				t.Fatalf("Greet(%q) = %q, want %q", tc.input, got, tc.want)
			}
		})
	}
}
