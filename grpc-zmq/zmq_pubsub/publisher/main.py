"""Python ZeroMQ client simulating a Model Server publishing internal state to EPP.

Features:
- Publishes state updates using ZeroMQ PUB sockets and MessagePack serialization.
- High-precision busy-wait sleep for accurate sub-5ms publish rates.
- Background CPU load simulation to quantify Python GIL contention under concurrent serving load.
"""

import time
import random
import string
import argparse
import uuid
import signal
import threading
import math
import zmq
import msgpack
import socket

# Global event to signal graceful shutdown across threads
shutdown_event = threading.Event()

# Shared state simulating model server queue length
queue_length = 0
state_lock = threading.Lock()

def signal_handler(signum, frame):
  """Catches SIGINT (Ctrl+C) to gracefully close the ZMQ socket."""
  print("\n[PUBLISHER] Graceful shutdown requested. Closing socket...")
  shutdown_event.set()

# Register signal handler for Ctrl+C (SIGINT)
signal.signal(signal.SIGINT, signal_handler)

def generate_random_string(length=10):
  letters = string.ascii_letters + string.digits
  return "".join(random.choice(letters) for _ in range(length))

def high_res_sleep(duration):
  """High-precision sleep using a busy-wait spin-lock.
  
  Standard OS time.sleep() has a granularity of 1-15ms on Linux, introducing significant
  jitter for high-frequency (sub-5ms) benchmark targets. Busy-waiting provides microsecond accuracy.
  """
  target = time.perf_counter() + duration
  while time.perf_counter() < target:
    pass

def cpu_bound_work(complexity=5000):
  """Simulates CPU-bound request processing (e.g. tokenization / prefill orchestration) to occupy the GIL."""
  val = 0.0
  for i in range(complexity):
    val += math.sin(i) * math.cos(i)
  return val

def request_server_simulator():
  """Background thread simulating concurrent inference requests and CPU load.
  
  Contends with the ZMQ network publishing thread for the Python GIL and the shared state lock.
  """
  global queue_length
  print("[PUBLISHER] Starting CPU-bound Request Server Simulator thread...")
  
  while not shutdown_event.is_set():
    # 1. Simulate CPU-bound work of serving a request (occupies GIL)
    cpu_bound_work(random.randint(5000, 10000))
    
    # 2. Update the shared queue length under lock (contends with ZMQ thread)
    with state_lock:
      # Simulate queue fluctuations (arrivals and departures)
      change = random.choice([-2, -1, 1, 2, 3])
      queue_length = max(0, queue_length + change)
      
    # Small sleep to yield CPU occasionally
    time.sleep(0.001)

def wait_for_dns(host, timeout=30):
  """Polls DNS until host resolves or timeout occurs (useful in K8s pod init)."""
  start = time.time()
  while time.time() - start < timeout:
    try:
      ip = socket.gethostbyname(host)
      print(f"[PUBLISHER] DNS resolved for {host} -> {ip}")
      return True
    except socket.gaierror:
      print(f"[PUBLISHER] Waiting for DNS resolution of {host}...")
      time.sleep(2)
  return False

def run_publisher(publisher_id, host, port, interval, benchmark_mode, simulate_load):
  global queue_length
  
  print(f"[PUBLISHER] Checking DNS for {host}...")
  if not wait_for_dns(host):
    print(f"[PUBLISHER] CRITICAL: DNS resolution failed for {host}")
    return

  context = zmq.Context()
  socket = context.socket(zmq.PUB)
  server_address = f"tcp://{host}:{port}"
  print(f"Connecting to subscriber at {server_address}...")
  socket.connect(server_address)
  
  # Crucial for ZMQ: allow connection to settle before sending
  time.sleep(0.5)

  if simulate_load:
    print("[PUBLISHER] Spawning background CPU-bound simulator thread...")
    server_thread = threading.Thread(target=request_server_simulator, daemon=True)
    server_thread.start()
  else:
    print("[PUBLISHER] Running in single-threaded mode (no CPU load).")

  seq_num = 0
  last_report = time.time()
  last_count = 0

  try:
    while not shutdown_event.is_set():
      seq_num += 1
      
      # Read the shared queue state under lock
      with state_lock:
        current_queue = queue_length
        
      state = {
          'publisher_id': publisher_id,
          'timestamp': int(time.time() * 1000),
          'sequence_number': seq_num,
          'payload': {
              'queue_length': current_queue,
              'status': 'normal' if current_queue < 10 else 'busy'
          }
      }
      
      payload = msgpack.packb(state)
      socket.send(payload)
      
      if not benchmark_mode:
        print(f"Publishing State: Seq={seq_num}, Queue={current_queue}...")
      
      # Telemetry in benchmark mode (every 1 second)
      if benchmark_mode:
        now = time.time()
        if now - last_report >= 1.0:
          elapsed = now - last_report
          msgs = seq_num - last_count
          rate = msgs / elapsed
          avg_interval = (elapsed / msgs) * 1000.0
          print(f"[BENCHMARK] Send Rate: {rate:.2f} msgs/sec | Avg Interval: {avg_interval:.2f} ms | Total: {seq_num}")
          last_report = now
          last_count = seq_num
      
      # Smart sleep: use spin-lock for sub-5ms, direct sleep for high frequency, incremental for slow rates
      if interval >= 0.1:
        for _ in range(int(interval * 10)):
          if shutdown_event.is_set():
            break
          time.sleep(0.1)
      elif interval > 0:
        if interval < 0.005:
          high_res_sleep(interval)
        else:
          time.sleep(interval)
  finally:
    print("\nClosing socket and context...")
    socket.close()
    context.term()
    print("Publisher stopped.")

def main():
  default_id = f"pub-zmq-{uuid.uuid4().hex[:8]}"

  parser = argparse.ArgumentParser(description="Publish state via ZMQ PUB (GIL demo).")
  parser.add_argument("--id", type=str, default=default_id, help="Unique identifier for this publisher.")
  parser.add_argument("--host", type=str, default="localhost", help="Subscriber host to connect to.")
  parser.add_argument("--port", type=int, default=5556, help="Subscriber port to connect to.")
  parser.add_argument("--interval", type=float, default=2.0, help="Interval in seconds between publishes.")
  parser.add_argument("--benchmark", action="store_true", help="Enable benchmark mode (quiet, prints throughput stats)")
  parser.add_argument("--simulate_load", action="store_true", help="Simulate CPU-bound request load and GIL contention")
  args = parser.parse_args()

  if args.simulate_load:
    print(f"=== ZMQ Publisher {args.id} (Multi-threaded GIL Demo) ===")
  else:
    print(f"=== ZMQ Publisher {args.id} (Single-threaded Mode) ===")
    
  if args.benchmark:
    print("Benchmark mode enabled (quiet).")
    
  print("Press Ctrl+C to stop publishing.")
  run_publisher(args.id, args.host, args.port, args.interval, args.benchmark, args.simulate_load)

if __name__ == "__main__":
  main()
