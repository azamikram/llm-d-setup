# State Synchronization Benchmark: gRPC vs ZeroMQ

This directory contains a comparative benchmarking harness designed to quantify latency, throughput, and jitter for high-frequency state synchronization between a **Model Server** (e.g., vLLM / Python publisher) and an **Endpoint Picker / EPP** (Go subscriber).

---

## Architectural Context

In distributed LLM serving systems, the routing layer (EPP) needs real-time visibility into backend model server states (e.g., KV cache occupancy, active request queue lengths, running iteration counts) to make optimal routing decisions.

This testbed evaluates two candidate transport protocols:

1. **gRPC Client Streaming (`grpc_pubsub/`)**:
   * **Protocol**: HTTP/2 with Protocol Buffers (`pubsub.proto`).
   * **Model**: Point-to-point client streaming RPC (`PublishStateStream`).
   * **Properties**: Strongly typed schemas, connection-oriented, multiplexed over single HTTP/2 connection.
2. **ZeroMQ PUB/SUB (`zmq_pubsub/`)**:
   * **Protocol**: Brokerless TCP socket with MessagePack binary serialization.
   * **Model**: Asynchronous publish/subscribe message bus.
   * **Properties**: Minimal framing overhead, lock-free network I/O, zero serialization ceremony.

---

## Key Performance Vectors

* **Inter-Arrival Jitter**: Measures variance in message delivery intervals at sub-millisecond to 10ms target frequencies (100 Hz – 10,000 Hz).
* **Python GIL Contention**: Evaluates publisher latency stability under simulated CPU-bound model serving workloads (`--simulate_load`).
* **Cross-Pod Kubernetes Latency**: Quantifies performance over virtual container networks under varying packet rates.

---

## Directory Structure

```
grpc-zmq/
├── README.md                  # This overview and guide
├── grpc_pubsub/               # gRPC client-streaming benchmark
│   ├── pubsub.proto           # Protobuf schema definition
│   ├── setup.sh               # Local setup & stub generator
│   ├── publisher/             # Python gRPC streaming client (Model Server simulator)
│   ├── subscriber/            # Go gRPC server with pool tracking & latency recorder (EPP simulator)
│   ├── kubernetes.yaml.template # K8s deployment template
│   ├── run_sweep.py           # Automated K8s parameter sweep runner
│   └── plot_benchmark.py      # Telemetry parsing & histogram/timeline plotting tool
└── zmq_pubsub/                # ZeroMQ PUB/SUB benchmark
    ├── setup.sh               # Local environment setup script
    ├── publisher/             # Python ZMQ PUB client (Model Server simulator)
    ├── subscriber/            # Go ZMQ SUB server with pool tracking (EPP simulator)
    ├── subscriber.yaml.template # K8s subscriber deployment template
    ├── publisher.yaml.template  # K8s publisher deployment template
    ├── run_sweep.py           # Automated K8s parameter sweep runner
    └── plot_benchmark.py      # Telemetry parsing & histogram/timeline plotting tool
```

---

## Quickstart

### 1. Local Setup
Run the bootstrap script inside each subproject directory to set up Python virtual environments and compile Go stubs/dependencies:

```bash
# Setup gRPC
cd grpc_pubsub && ./setup.sh && cd ..

# Setup ZeroMQ
cd zmq_pubsub && ./setup.sh && cd ..
```

### 2. Local Loopback Test

#### gRPC:
```bash
# Terminal 1 (Subscriber / EPP)
cd grpc_pubsub && go run subscriber/main.go --port=50051 --benchmark

# Terminal 2 (Publisher / Model Server)
cd grpc_pubsub && source venv/bin/activate
python3 publisher/main.py --port=50051 --interval=0.001 --benchmark --simulate_load
```

#### ZeroMQ:
```bash
# Terminal 1 (Subscriber / EPP)
cd zmq_pubsub && go run subscriber/main.go --port=5556 --benchmark

# Terminal 2 (Publisher / Model Server)
cd zmq_pubsub && source venv/bin/activate
python3 publisher/main.py --port=5556 --interval=0.001 --benchmark --simulate_load
```

### 3. Automated Kubernetes Sweep
To run a multi-interval benchmark sweep (0.1ms, 0.5ms, 1ms, 5ms, 10ms) on a Kubernetes cluster:

```bash
# Run gRPC sweep
cd grpc_pubsub && python3 run_sweep.py

# Run ZeroMQ sweep
cd zmq_pubsub && python3 run_sweep.py
```

Each sweep run generates:
* `sweep_results.csv`: Table of mean and p99 latency deltas per interval.
* `benchmark_plot_<interval>ms.png`: Time-series and log-scale distribution plots.
