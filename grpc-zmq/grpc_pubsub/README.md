# gRPC Pub/Sub State Synchronization Example (Go & Python)

This project demonstrates a **Publisher/Subscriber (Pub/Sub)** architecture using gRPC:
*   **Python Clients (Publishers)**: Periodically publish their internal state. Each publisher has a unique ID.
*   **Go Server (Subscriber)**: Subscribes to all active publishers, maintains a dynamic state pool (internal memory), and visualizes the pool state in real-time.

Supports both **Local Loopback (Secure)** and **Remote Network (Insecure)** connections, with a built-in **Benchmark Mode** for high-frequency throughput testing.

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
sudo apt-get install -y python3-venv python3-grpcio python3-grpc-tools
```

## Environment Setup

Always run the setup script first to generate the gRPC stubs and resolve Go dependencies:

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
go run subscriber/main.go --port=50051

# Benchmark Mode (Quiet, 1s telemetry)
go run subscriber/main.go --port=50051 --benchmark
```

### 2. Start Python Publishers (Clients)
Open a new terminal, activate the venv, and run the publisher:

```bash
source venv/bin/activate

# Normal Mode (2s interval)
python3 publisher/main.py --port=50051 --interval=2

# Benchmark Mode (1ms interval / 1000 Hz)
python3 publisher/main.py --port=50051 --interval=0.001 --benchmark
```

---

## Running on Kubernetes (Real Network Test)

To test the performance of the client streaming over an actual virtual network, you can deploy the subscriber and publishers as Kubernetes pods.

### 1. Build the Container Images
First, ensure you have run `./setup.sh` locally to generate the stubs. Then build the Docker images:

```bash
# Build Go Subscriber
docker build -t grpc-subscriber:latest -f subscriber/Dockerfile .

# Build Python Publisher
docker build -t grpc-publisher:latest -f publisher/Dockerfile .
```

### 2. Load Images into your Local Cluster (if using Minikube/Kind)
```bash
# For Minikube:
minikube image load grpc-subscriber:latest
minikube image load grpc-publisher:latest

# For Kind:
kind load docker-image grpc-subscriber:latest grpc-publisher:latest
```

### 3. Deploy to Kubernetes
Apply the single manifest which creates the Subscriber Service, Subscriber Deployment, and Publisher Deployment:

```bash
kubectl apply -f kubernetes.yaml
```

### 4. Monitor the Experiment
Watch the subscriber receive updates over the network in real-time:

```bash
# View Go Subscriber benchmark telemetry
kubectl logs -f deployment/subscriber

# View Python Publisher send rate
kubectl logs -f deployment/publisher
```

### 5. Scale the Experiment (Multiple Publishers)
Scale the publisher deployment to see the Go subscriber manage a pool of multiple high-frequency streaming clients concurrently:

```bash
kubectl scale deployment/publisher --replicas=3
```

---

## Project Structure
*   `pubsub.proto`: Protocol buffer definition.
*   `subscriber/main.go`: Go gRPC server (Subscriber) with pool tracking and benchmark mode.
*   `publisher/main.py`: Python gRPC client (Publisher) with streaming and benchmark mode.
*   `subscriber/Dockerfile`: Multi-stage Dockerfile for the Go subscriber.
*   `publisher/Dockerfile`: Dockerfile for the Python publisher.
*   `kubernetes.yaml`: Kubernetes Service and Deployment manifests.
*   `setup.sh`: Environment bootstrap script.
*   `README.md`: Setup and run instructions.
