# ZMQ Pub/Sub State Synchronization Example (Go & Python)

This project demonstrates a **Publisher/Subscriber (Pub/Sub)** architecture using ZeroMQ (ZMQ) and Msgpack:
*   **Python Clients (Publishers)**: Periodically publish their internal state. Each publisher has a unique ID.
*   **Go Server (Subscriber)**: Subscribes to all active publishers, maintains a dynamic state pool (internal memory), and visualizes the pool state in real-time.

Supports both **Local Loopback** and **Remote Network** connections, with a built-in **Benchmark Mode** for high-frequency throughput testing.

---

## Prerequisites

Ensure you have the following installed on your gLinux system:
*   Go (1.20+)
*   Python (3.9+)
*   Docker (for containerization)
*   `kubectl` and a local Kubernetes cluster (e.g., Minikube, Kind, or GKE)

### Install gLinux System Packages (Local Run Only)
To bypass internal python package restrictions (Airlock) and ensure virtual environment support for local runs:
```bash
sudo apt-get install -y python3-venv python3-zmq python3-msgpack
```

## Environment Setup

Always run the setup script first to resolve dependencies:

```bash
chmod +x setup.sh
./setup.sh
```

---

## Running Locally (Host Loopback)

### 1. Start the Go Subscriber (Server)
Run in benchmark mode (quiet, throughput stats) or normal mode (verbose, pool visualization):

```bash
# Normal Mode (Verbose)
go run subscriber/main.go --port=5556

# Benchmark Mode (Quiet, exits after duration)
go run subscriber/main.go --port=5556 --benchmark --benchmark_duration=60
```

### 2. Start Python Publishers (Clients)
Open a new terminal, activate the venv, and run the publisher:

```bash
source venv/bin/activate

# Normal Mode (2s interval)
python3 publisher/main.py --port=5556 --interval=2

# Benchmark Mode (1ms interval / 1000 Hz)
python3 publisher/main.py --port=5556 --interval=0.001 --benchmark
```

---

## Running on Kubernetes (Real Network Test)

To test the performance of the streaming over an actual virtual network, you can deploy the subscriber and publishers as Kubernetes pods.

### 1. Build the Container Images
Ensure you have run `./setup.sh` locally first. Then build the Docker images:

```bash
# Build Go Subscriber
docker build -t zmq-subscriber:latest -f subscriber/Dockerfile .

# Build Python Publisher
docker build -t zmq-publisher:latest -f publisher/Dockerfile .
```

### 2. Load Images into your Local Cluster (if using Minikube/Kind)
```bash
# For Minikube:
minikube image load zmq-subscriber:latest
minikube image load zmq-publisher:latest

# For Kind:
kind load docker-image zmq-subscriber:latest zmq-publisher:latest
```

### 3. Deploy to Kubernetes
Apply the single manifest which creates the Namespace, Subscriber Service, Subscriber Deployment, and Publisher Deployment:

```bash
kubectl apply -f kubernetes.yaml
```

### 4. Monitor the Experiment
Watch the subscriber receive updates over the network in real-time:

```bash
# View Go Subscriber benchmark telemetry
kubectl logs -n zmq-ns -f deployment/subscriber

# View Python Publisher send rate
kubectl logs -n zmq-ns -f deployment/publisher
```

### 5. Scale the Experiment (Multiple Publishers)
Scale the publisher deployment to see the Go subscriber manage a pool of multiple high-frequency streaming clients concurrently:

```bash
kubectl scale -n zmq-ns deployment/publisher --replicas=3
```

---

## Project Structure
*   `subscriber/main.go`: Go ZMQ server (Subscriber) with pool tracking and benchmark mode.
*   `publisher/main.py`: Python ZMQ client (Publisher) with streaming and benchmark mode.
*   `subscriber/Dockerfile`: Multi-stage Dockerfile for the Go subscriber.
*   `publisher/Dockerfile`: Dockerfile for the Python publisher.
*   `kubernetes.yaml`: Kubernetes Service and Deployment manifests.
*   `setup.sh`: Environment bootstrap script.
*   `plot_benchmark.py`: Script to parse subscriber benchmark logs and plot deltas.
*   `README.md`: Setup and run instructions.
