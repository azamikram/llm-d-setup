#!/bin/bash
set -e

# Setup local directory structure
mkdir -p pb publisher subscriber bin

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
  pip install --upgrade pip
  pip install grpcio grpcio-tools
  PYTHON_BIN="venv/bin/python3"
else
  echo "venv creation failed. Setting up user-level Python environment..."
  if ! python3 -m pip --version &> /dev/null; then
    echo "pip not found. Bootstrapping pip..."
    curl -sSL https://bootstrap.pypa.io/get-pip.py -o get-pip.py
    python3 get-pip.py --user
    rm get-pip.py
  fi
  export PATH="$HOME/.local/bin:$PATH"
  python3 -m pip install --user grpcio grpcio-tools
  PYTHON_BIN="python3"
fi

echo "=== Generating Python Stubs ==="
$PYTHON_BIN -m grpc_tools.protoc -I. --python_out=publisher --grpc_python_out=publisher pubsub.proto
echo "Python stubs generated in publisher/"

echo "=== Checking for protoc ==="
if [ -f "bin/protoc" ]; then
  echo "Using locally installed protoc in bin/"
  export PATH="$(pwd)/bin:$PATH"
elif ! command -v protoc &> /dev/null; then
  echo "protoc not found in PATH. Downloading a local copy..."
  PROTOC_ZIP="protoc-25.3-linux-x86_64.zip"
  curl -L -o "$PROTOC_ZIP" "https://github.com/protocolbuffers/protobuf/releases/download/v25.3/$PROTOC_ZIP"
  unzip -o "$PROTOC_ZIP" -d protoc_temp
  mv -f protoc_temp/bin/protoc bin/
  rm -rf protoc_temp "$PROTOC_ZIP"
  export PATH="$(pwd)/bin:$PATH"
  echo "Local protoc installed in bin/"
else
  echo "Using system protoc: $(which protoc)"
fi

echo "=== Installing Go proto plugins ==="
# Install plugins locally into bin/ to avoid polluting global go path
GOBIN="$(pwd)/bin" go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.33.0
GOBIN="$(pwd)/bin" go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.3.0

echo "=== Generating Go Stubs ==="
PATH="$(pwd)/bin:$PATH" protoc --go_out=. --go_opt=module=grpc-sample --go-grpc_out=. --go-grpc_opt=module=grpc-sample pubsub.proto
echo "Go stubs generated in pb/"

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
