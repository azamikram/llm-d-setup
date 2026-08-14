# gRPC Pub/Sub State Synchronization Benchmark (Go & Python)

This project benchmarks **gRPC Client Streaming** for real-time state synchronization between a **Model Server** (Python client publisher) and an **Endpoint Picker / EPP** (Go server subscriber).

---

## Architecture Overview

* **Python Client (`publisher/main.py`)**:
  * Simulates a model serving worker streaming internal metrics (e.g., queue lengths, iteration state).
  * Uses gRPC client streaming RPC (`PublishStateStream`) defined in [`pubsub.proto`](file:///usr/local/google/home/azamikram/llm-d-setup/grpc-zmq/grpc_pubsub/pubsub.proto).
  * Includes a busy-wait spin-lock for high-precision sub-5ms publish intervals (`--interval=0.001`).
  * Supports simulated CPU-bound request processing (`--simulate_load`) to evaluate Python GIL contention impact on state publishing.
* **Go Server (`subscriber/main.go`)**:
  * Simulates the Endpoint Picker (EPP) receiving streamed states from active model replicas.
  * Maintains an in-memory thread-safe state pool (`map[string]*pb.State`).
  * In `--benchmark` mode, tracks microsecond-accurate arrival deltas across an active window (`--benchmark_duration=60`) and dumps telemetry for automated visualization.

---

## Prerequisites

* Go (1.20+)
* Python (3.9+)
* Docker & `kubectl` (if deploying to Kubernetes)

---

## Setup

Run the bootstrap script to generate Python stubs, install local Go protoc plugins, and generate Go pb packages:

```bash
chmod +x setup.sh
./setup.sh
```

---

## Running Locally

### 1. Start Go Subscriber
```bash
# Benchmark Mode (records arrival deltas, quiet)
go run subscriber/main.go --port=50051 --benchmark --benchmark_duration=60

# Normal Mode (verbose pool state visualization)
go run subscriber/main.go --port=50051
```

### 2. Start Python Publisher
```bash
source venv/bin/activate

# Benchmark Mode with CPU load simulation (1ms interval / 1000 Hz)
python3 publisher/main.py --port=50051 --interval=0.001 --benchmark --simulate_load

# Normal Mode (2s interval)
python3 publisher/main.py --port=50051 --interval=2.0
```

---

## Kubernetes Benchmarking

### Automated Parameter Sweep
Use [`run_sweep.py`](file:///usr/local/google/home/azamikram/llm-d-setup/grpc-zmq/grpc_pubsub/run_sweep.py) to run an automated sweep across multiple target intervals (0.1ms, 0.5ms, 1.0ms, 5.0ms, 10.0ms):

```bash
python3 run_sweep.py
```

Outputs:
* `sweep_results.csv`: Table containing Mean and P99 latencies per interval.
* `benchmark_plot_<interval>ms.png`: Time-series and log-scale distribution plots.

### Manual Container Build & Deployment
```bash
# 1. Build images
docker build -t grpc-subscriber:latest -f subscriber/Dockerfile .
docker build -t grpc-publisher:latest -f publisher/Dockerfile .

# 2. Deploy using template
sed -e 's/{{INTERVAL}}/0.001000/g' -e 's/{{DURATION}}/60/g' kubernetes.yaml.template > kubernetes.yaml
kubectl apply -f kubernetes.yaml

# 3. View telemetry
kubectl logs -n grpc-ns -f deployment/subscriber
```

### Standalone Plotting
To plot results from a saved subscriber log:
```bash
python3 plot_benchmark.py <path_to_subscriber.log> [output_image_path.png]
```
