FROM python:3.13-slim
WORKDIR /app

# Install gRPC and protobuf runtime + compiler tools
RUN pip install --no-cache-dir grpcio grpcio-tools protobuf

# Copy proto and source code
COPY pubsub.proto .
RUN mkdir -p publisher
COPY publisher/main.py ./publisher/
RUN touch publisher/__init__.py

# Compile stubs inside the publisher directory to match imports
RUN python -m grpc_tools.protoc -I. --python_out=publisher/ --grpc_python_out=publisher/ pubsub.proto

ENV PYTHONPATH=/app

ENTRYPOINT ["python", "publisher/main.py"]
