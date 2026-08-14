# Stage 1: Build the Go binary
FROM golang:1.26-alpine AS builder
WORKDIR /app
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -o subscriber-bin subscriber/main.go

# Stage 2: Final minimal image
FROM alpine:latest
WORKDIR /app
COPY --from=builder /app/subscriber-bin .
EXPOSE 50051
ENTRYPOINT ["./subscriber-bin"]
