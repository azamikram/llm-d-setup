FROM python:3.13-slim
WORKDIR /app

# Install ZMQ and Msgpack
RUN pip install --no-cache-dir pyzmq msgpack

# Copy source code
# We copy it to a 'publisher' folder to match the module structure if needed,
# or just copy main.py to root.
# In main.py we had: `import publisher.pubsub_pb2` in gRPC.
# In ZMQ main.py we don't have imports from publisher subfolder, except maybe if we run it as module.
# Let's check imports in ZMQ main.py:
# It only imports standard libs and zmq, msgpack.
# So we can just copy main.py to root and run it.
COPY publisher/main.py .

ENTRYPOINT ["python", "-u", "main.py"]
