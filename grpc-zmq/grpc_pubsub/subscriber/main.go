package main

import (
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"sync"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/local"
	"google.golang.org/grpc/reflection"

	pb "grpc-sample/pb"
)

var (
	port              = flag.Int("port", 50051, "The subscriber server port")
	benchmark         = flag.Bool("benchmark", false, "Enable benchmark mode (quiet, prints throughput stats)")
	insecure          = flag.Bool("insecure", false, "Disable local credentials (required for remote connections)")
	benchmarkDuration = flag.Int("benchmark_duration", 60, "Duration of the benchmark active window in seconds")
)

// subscriberServer implements the gRPC StateSubscriber service.
// It maintains an in-memory pool of all active publisher states and measures arrival latencies.
type subscriberServer struct {
	pb.UnimplementedStateSubscriberServer
	mu            sync.Mutex
	publisherPool map[string]*pb.State // Thread-safe state map keyed by publisher ID
}

// PublishStateStream implements the client-streaming RPC.
// Receives a stream of State updates from a publisher. In benchmark mode, measures inter-arrival
// latency deltas in microseconds across an active measurement window.
func (s *subscriberServer) PublishStateStream(stream pb.StateSubscriber_PublishStateStreamServer) error {
	var pubID string
	var count int32

	// Benchmark active window state machine
	var benchmarkActive bool
	var benchmarkStartTime time.Time
	var lastArrival time.Time
	var deltas []int64 // Inter-arrival intervals stored in microseconds

	duration := time.Duration(*benchmarkDuration) * time.Second

	for {
		req, err := stream.Recv()

		// Helper to report collected deltas
		reportAndClose := func() {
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

		if err == io.EOF {
			log.Printf("[SUBSCRIBER] Publisher %q closed the stream.", pubID)
			reportAndClose()
			return stream.SendAndClose(&pb.StreamSummary{
				PublisherId:           pubID,
				TotalMessagesReceived: count,
				Success:               true,
			})
		}
		if err != nil {
			log.Printf("[SUBSCRIBER] Error receiving from stream: %v", err)
			reportAndClose()
			return err
		}

		state := req.GetState()
		pubID = state.GetPublisherId()
		count++

		s.mu.Lock()
		s.publisherPool[pubID] = state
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
					log.Printf("[BENCHMARK] Duration reached. Closing stream from server side.")
					reportAndClose()
					return stream.SendAndClose(&pb.StreamSummary{
						PublisherId:           pubID,
						TotalMessagesReceived: count,
						Success:               true,
					})
				} else {
					delta := now.Sub(lastArrival)
					deltas = append(deltas, delta.Microseconds())
					lastArrival = now
				}
			}
		} else {
			log.Printf("[SUBSCRIBER] Stream update from Publisher %q (Seq=%d, Payload=%q)", 
				pubID, state.GetSequenceNumber(), state.GetPayload())
			s.visualizePool()
		}
	}
}

func (s *subscriberServer) visualizePool() {
	s.mu.Lock()
	defer s.mu.Unlock()

	log.Printf("--- Current Subscriber State Pool (Size: %d) ---", len(s.publisherPool))
	for id, state := range s.publisherPool {
		log.Printf("  -> Publisher %q: Seq=%d | Last Update=%d | Payload=%q",
			id, state.GetSequenceNumber(), state.GetTimestamp(), state.GetPayload())
	}
	log.Println("------------------------------------------------")
}

func main() {
	flag.Parse()
	log.SetOutput(os.Stdout)
	lis, err := net.Listen("tcp", fmt.Sprintf(":%d", *port))
	if err != nil {
		log.Fatalf("failed to listen: %v", err)
	}

	var opts []grpc.ServerOption
	if *insecure {
		log.Println("Running in INSECURE mode (allowing remote connections)")
	} else {
		log.Println("Running in SECURE mode (local credentials only)")
		opts = append(opts, grpc.Creds(local.NewCredentials()))
	}

	s := grpc.NewServer(opts...)

	serverImpl := &subscriberServer{
		publisherPool: make(map[string]*pb.State),
	}

	pb.RegisterStateSubscriberServer(s, serverImpl)
	reflection.Register(s)

	log.Printf("Subscriber server listening at %v", lis.Addr())
	if err := s.Serve(lis); err != nil {
		log.Fatalf("failed to serve: %v", err)
	}
}
