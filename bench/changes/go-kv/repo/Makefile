BIN := bin/kv

.PHONY: build test vet clean

build:
	go build -o $(BIN) ./cmd/kv

test:
	go test ./...

vet:
	go vet ./...

clean:
	rm -rf bin
