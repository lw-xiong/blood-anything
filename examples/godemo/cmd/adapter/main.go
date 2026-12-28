package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"godemo"
)

type param struct {
	Name string `json:"name"`
	Type string `json:"type"`
}

type unit struct {
	Key     string  `json:"key"`
	Module  string  `json:"module"`
	Func    string  `json:"func"`
	File    string  `json:"file"`
	Params  []param `json:"params"`
	Returns string  `json:"returns"`
}

func units() []unit {
	return []unit{
		{Key: "app:slugify", Module: "app", Func: "slugify", File: "app.go", Params: []param{{"text", "str"}}, Returns: "str"},
		{Key: "app:sum", Module: "app", Func: "sum", File: "app.go", Params: []param{{"a", "i64"}, {"b", "i64"}}, Returns: "i64"},
		{Key: "app:clamp", Module: "app", Func: "clamp", File: "app.go", Params: []param{{"value", "i64"}, {"low", "i64"}, {"high", "i64"}}, Returns: "i64"},
	}
}

type request struct {
	ID   int               `json:"id"`
	Key  string            `json:"key"`
	Args []json.RawMessage `json:"args"`
}

type response struct {
	ID    int    `json:"id"`
	OK    bool   `json:"ok"`
	Value any    `json:"value,omitempty"`
	Error string `json:"error,omitempty"`
}

func decodeStr(raw json.RawMessage) (string, error) {
	var v string
	err := json.Unmarshal(raw, &v)
	return v, err
}

func decodeInt(raw json.RawMessage) (int64, error) {
	var v int64
	err := json.Unmarshal(raw, &v)
	return v, err
}

func call(req request) (any, error) {
	switch req.Key {
	case "app:slugify":
		if len(req.Args) != 1 {
			return nil, fmt.Errorf("arity")
		}
		text, err := decodeStr(req.Args[0])
		if err != nil {
			return nil, err
		}
		return godemo.Slugify(text), nil
	case "app:sum":
		if len(req.Args) != 2 {
			return nil, fmt.Errorf("arity")
		}
		a, err := decodeInt(req.Args[0])
		if err != nil {
			return nil, err
		}
		b, err := decodeInt(req.Args[1])
		if err != nil {
			return nil, err
		}
		return godemo.Sum(a, b), nil
	case "app:clamp":
		if len(req.Args) != 3 {
			return nil, fmt.Errorf("arity")
		}
		value, err := decodeInt(req.Args[0])
		if err != nil {
			return nil, err
		}
		low, err := decodeInt(req.Args[1])
		if err != nil {
			return nil, err
		}
		high, err := decodeInt(req.Args[2])
		if err != nil {
			return nil, err
		}
		return godemo.Clamp(value, low, high), nil
	}
	return nil, fmt.Errorf("unknown unit %s", req.Key)
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: adapter list|call")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "list":
		enc := json.NewEncoder(os.Stdout)
		enc.Encode(map[string]any{"units": units()})
	case "call":
		scanner := bufio.NewScanner(os.Stdin)
		scanner.Buffer(make([]byte, 1024*1024), 1024*1024)
		enc := json.NewEncoder(os.Stdout)
		for scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if line == "" {
				continue
			}
			var req request
			if err := json.Unmarshal([]byte(line), &req); err != nil {
				enc.Encode(response{OK: false, Error: err.Error()})
				continue
			}
			value, err := call(req)
			if err != nil {
				enc.Encode(response{ID: req.ID, OK: false, Error: err.Error()})
				continue
			}
			enc.Encode(response{ID: req.ID, OK: true, Value: value})
		}
	default:
		os.Exit(2)
	}
}
