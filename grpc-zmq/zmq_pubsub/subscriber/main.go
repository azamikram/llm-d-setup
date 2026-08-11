package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"sync"
	"time"

	"github.com/go-zeromq/zmq4"
	"github.com/vmihailenco/msgpack/v5"
)

var (
	port              = flag.Int("port", 5556, "The subscriber port to bind to")
	benchmark         = flag.Bool("benchmark", false, "Enable benchmark mode (quiet, prints throughput stats)")
	benchmarkDuration = flag.Int("benchmark_duration", 60, "Duration of the benchmark active window in seconds")
)

// State represents the deserialized MessagePack payload from the publisher.
type State struct {
	PublisherID    string         `msgpack:"publisher_id"`
	Timestamp      int64          `msgpack:"timestamp"`
	SequenceNumber int            `msgpack:"sequence_number"`
	Payload        map[string]any `msgpack:"payload"`
}

// subscriberServer manages the in-memory pool of model server states.
type subscriberServer struct {
	mu            sync.Mutex
	publisherPool map[string]*State // Thread-safe state map keyed by publisher ID
}

func main() {
	flag.Parse()
	log.SetOutput(os.Stdout)

	ctx := context.Background()
	// Initialize ZeroMQ SUB socket with unique identity
	sub := zmq4.NewSub(ctx, zmq4.WithID(zmq4.SocketIdentity("sub-server")))
	defer sub.Close()

	addr := fmt.Sprintf("tcp://*:%d", *port)
	log.Printf("Subscriber server binding to %s", addr)
	if err := sub.Listen(addr); err != nil {
		log.Fatalf("failed to listen: %v", err)
	}

	// Subscribe to all topics (empty string matches all incoming frames)
	if err := sub.SetOption(zmq4.OptionSubscribe, ""); err != nil {
		log.Fatalf("failed to subscribe: %v", err)
	}

	server := &subscriberServer{
		publisherPool: make(map[string]*State),
	}

	log.Printf("Subscriber server listening at %s", addr)
	server.run(ctx, sub)
}

func (s *subscriberServer) run(ctx context.Context, sub zmq4.Socket) {
	var count int32

	// Benchmark active window state
	var benchmarkActive bool
	var benchmarkStartTime time.Time
	var lastArrival time.Time
	var deltas []int64 // Stored in microseconds

	duration := time.Duration(*benchmarkDuration) * time.Second

	reportAndExit := func() {
		if len(deltas) > 0 {
			log.Printf("[BENCHMARK] Active window finished. Total messages during window: %d", len(deltas)+1)
			var sum int64
			var min int64 = 99999999
			var max int64 = -1
			for _, d := range deltas {
				sum += d
				if d < min {
					min = d
				}
				if d > max {
					max = d
				}
			}
			avg := float64(sum) / float64(len(deltas))
			log.Printf("[BENCHMARK] Stats: Min=%d us | Max=%d us | Avg=%.2f us (%.2f ms)",
				min, max, avg, avg/1000.0)


			// Dump raw data to stdout for plotting
			fmt.Println("=== BENCHMARK DATA START ===")
			fmt.Print("[")
			for i, d := range deltas {
				if i > 0 {
					fmt.Print(",")
				}
				fmt.Printf("%d", d)
			}
			fmt.Println("]")
			fmt.Println("=== BENCHMARK DATA END ===")
		}
	}

	for {
		msg, err := sub.Recv()
		if err != nil {
			log.Printf("[SUBSCRIBER] Error receiving from socket: %v", err)
			reportAndExit()
			return
		}

		// ZMQ message can be multipart. We assume single frame for simplicity.
		if len(msg.Frames) == 0 {
			log.Printf("[SUBSCRIBER] Received empty message")
			continue
		}

		var state State
		if err := msgpack.Unmarshal(msg.Frames[0], &state); err != nil {
			log.Printf("[SUBSCRIBER] Error decoding msgpack: %v", err)
			continue
		}

		pubID := state.PublisherID
		count++

		s.mu.Lock()
		s.publisherPool[pubID] = &state
		s.mu.Unlock()

		now := time.Now()

		if *benchmark {
			if !benchmarkActive && len(deltas) == 0 {
				// First message received, start the active benchmark window
				benchmarkActive = true
				benchmarkStartTime = now
				lastArrival = now
				log.Printf("[BENCHMARK] First message received from %q. Starting active window of %d seconds...",
					pubID, *benchmarkDuration)
			} else if benchmarkActive {
				elapsed := now.Sub(benchmarkStartTime)
				if elapsed >= duration {
					benchmarkActive = false
					log.Printf("[BENCHMARK] Duration reached. Entering idle state to preserve logs.")
					reportAndExit()
					select {} // Block forever
				} else {
					delta := now.Sub(lastArrival)
					deltas = append(deltas, delta.Microseconds())
					lastArrival = now
				}
			}
		} else {
			log.Printf("[SUBSCRIBER] Update from Publisher %q (Seq=%d, Payload=%+v)",
				pubID, state.SequenceNumber, state.Payload)

			if queueLengthVal, ok := state.Payload["queue_length"]; ok {
				var queueLength int64
				var typeOk bool
				switch v := queueLengthVal.(type) {
				case int:
					queueLength = int64(v)
					typeOk = true
				case int8:
					queueLength = int64(v)
					typeOk = true
				case int16:
					queueLength = int64(v)
					typeOk = true
				case int32:
					queueLength = int64(v)
					typeOk = true
				case int64:
					queueLength = v
					typeOk = true
				case uint:
					queueLength = int64(v)
					typeOk = true
				case uint8:
					queueLength = int64(v)
					typeOk = true
				case uint16:
					queueLength = int64(v)
					typeOk = true
				case uint32:
					queueLength = int64(v)
					typeOk = true
				case uint64:
					queueLength = int64(v)
					typeOk = true
				case float32:
					queueLength = int64(v)
					typeOk = true
				case float64:
					queueLength = int64(v)
					typeOk = true
				}

				if typeOk {
					if queueLength > 5 {
						log.Printf("[WARNING] High load detected on Publisher %q! Queue length: %d", pubID, queueLength)
					}
				} else {
					log.Printf("[SUBSCRIBER] Warning: queue_length has unexpected type %T", queueLengthVal)
				}
			}

			s.visualizePool()
		}
	}
}

func (s *subscriberServer) visualizePool() {
	s.mu.Lock()
	defer s.mu.Unlock()

	log.Printf("--- Current Subscriber State Pool (Size: %d) ---", len(s.publisherPool))
	for id, state := range s.publisherPool {
		log.Printf("  -> Publisher %q: Seq=%d | Last Update=%d | Payload=%+v",
			id, state.SequenceNumber, state.Timestamp, state.Payload)
	}
	log.Println("------------------------------------------------")
}
