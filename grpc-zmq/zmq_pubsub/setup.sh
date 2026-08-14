#!/bin/bash
set -e

# Setup local directory structure
mkdir -p publisher subscriber

echo "=== Setting up Python environment ==="
if [ -d "venv" ] && [ ! -f "venv/bin/activate" ]; then
  echo "Cleaning up broken venv..."
  rm -rf venv
fi

USE_VENV=true
if [ ! -d "venv" ]; then
  python3 -m venv venv --system-site-packages || USE_VENV=false
fi

if [ "$USE_VENV" = true ]; then
  echo "Using virtual environment..."
  source venv/bin/activate
  PYTHON_BIN="venv/bin/python3"
else
  echo "venv creation failed. Using system Python..."
  PYTHON_BIN="python3"
fi

echo "=== Checking Python Dependencies ==="
if $PYTHON_BIN -c "import zmq, msgpack" &> /dev/null; then
  echo "Python dependencies (zmq, msgpack) are already installed."
else
  echo "Installing Python dependencies..."
  if [ "$USE_VENV" = true ]; then
    pip install --upgrade pip
    pip install pyzmq msgpack
  else
    export PATH="$HOME/.local/bin:$PATH"
    python3 -m pip install --user pyzmq msgpack
  fi
fi

echo "=== Initializing Go Module ==="
if [ ! -f "go.mod" ]; then
  go mod init grpc-sample/examples/zmq_pubsub
fi

echo "=== Getting Go dependencies ==="
go get github.com/go-zeromq/zmq4
go get github.com/vmihailenco/msgpack/v5

echo "=== Tidying Go module ==="
go mod tidy

echo "=== Setup Complete! ==="
echo "To run the Go subscriber (server):"
echo "  go run subscriber/main.go"
echo ""
echo "To run the Python publisher (client):"
if [ "$USE_VENV" = true ]; then
  echo "  source venv/bin/activate"
fi
echo "  python3 publisher/main.py"
