#!/usr/bin/env python3
"""Standalone ZMQ SUB subscriber client for receiving vLLM engine metrics.

No vLLM package dependencies required. Requires: pyzmq, msgspec
"""

import argparse
from typing import Any, Optional
import msgspec
import zmq


class ZmqMetricsStats(msgspec.Struct):
    """Snapshot of metrics published over ZMQ."""

    num_requests_running: int = 0
    num_requests_waiting: int = 0
    kv_cache_usage_perc: float = 0.0
    cache_config_info: Optional[dict[str, Any]] = None
    engine_id: Optional[str] = None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Standalone subscriber for vLLM ZMQ metrics publisher."
    )
    parser.add_argument(
        "--host",
        type=str,
        default="localhost",
        help="Host address of the vLLM ZMQ metrics publisher (default: localhost)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5556,
        help="Port of the vLLM ZMQ metrics publisher (default: 5556)",
    )
    args = parser.parse_args()

    endpoint = f"tcp://{args.host}:{args.port}"
    print(f"Connecting to ZMQ metrics publisher at {endpoint}...")

    context = zmq.Context()
    socket = context.socket(zmq.SUB)
    socket.connect(endpoint)
    socket.setsockopt(zmq.SUBSCRIBE, b"")

    decoder = msgspec.msgpack.Decoder(type=ZmqMetricsStats)

    try:
        while True:
            raw_msg = socket.recv()
            try:
                stats: ZmqMetricsStats = decoder.decode(raw_msg)
                print(
                    f"[Engine {stats.engine_id}] "
                    f"Running: {stats.num_requests_running} | "
                    f"Waiting: {stats.num_requests_waiting} | "
                    f"KV Usage: {stats.kv_cache_usage_perc:.2f}%"
                )
                if stats.cache_config_info:
                    print(f"  Cache Info: {stats.cache_config_info}")
            except Exception:
                data = msgspec.msgpack.decode(raw_msg)
                print(f"Received raw metrics: {data}")
    except KeyboardInterrupt:
        print("\nExiting ZMQ metrics subscriber.")
    finally:
        socket.close()
        context.term()


if __name__ == "__main__":
    main()
