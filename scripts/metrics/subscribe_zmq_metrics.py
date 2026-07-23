#!/usr/bin/env python3
"""Clean standalone ZMQ SUB subscriber for model server metrics.

Decodes msgpack payloads and prints ZmqMetricsStats fields.
"""

import argparse
from dataclasses import dataclass
from typing import Any, Optional
import msgpack
import zmq


@dataclass
class ZmqMetricsStats:
    """Snapshot of metrics published over ZMQ."""

    num_requests_running: int = 0
    num_requests_waiting: int = 0
    kv_cache_usage_perc: float = 0.0
    cache_config_info: Optional[dict[str, Any]] = None
    engine_id: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ZmqMetricsStats":
        return cls(
            num_requests_running=data.get("num_requests_running", 0),
            num_requests_waiting=data.get("num_requests_waiting", 0),
            kv_cache_usage_perc=float(data.get("kv_cache_usage_perc", 0.0)),
            cache_config_info=data.get("cache_config_info"),
            engine_id=str(data.get("engine_id")) if data.get("engine_id") is not None else None,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Subscribe to ZMQ metrics from specified model server hosts."
    )
    parser.add_argument(
        "--hosts",
        nargs="+",
        required=True,
        help="List of hostnames, IP addresses, or endpoints (e.g. 127.0.0.1:15556 10.100.2.6:5556)",
    )
    parser.add_argument(
        "--default-port",
        type=int,
        default=5556,
        help="Default port to append if host does not include port (default: 5556)",
    )
    parser.add_argument(
        "--topic",
        type=str,
        default="",
        help="ZMQ subscription topic filter (default: '' for all messages)",
    )
    args = parser.parse_args()

    context = zmq.Context()
    socket = context.socket(zmq.SUB)

    print("Connecting to ZMQ endpoints:")
    for item in args.hosts:
        if ":" in item and not item.startswith("tcp://"):
            endpoint = f"tcp://{item}"
        elif item.startswith("tcp://"):
            endpoint = item
        else:
            endpoint = f"tcp://{item}:{args.default_port}"
        print(f"  Connecting to {endpoint}...")
        socket.connect(endpoint)

    socket.setsockopt(zmq.SUBSCRIBE, args.topic.encode("utf-8"))
    print("\nListening for decoded ZMQ metrics (Ctrl+C to stop)...\n")

    message_count = 0
    try:
        while True:
            raw_msg = socket.recv()
            message_count += 1

            if message_count <= 3 or message_count % 100 == 0:
                try:
                    decoded_data = msgpack.unpackb(raw_msg, raw=False)
                    if isinstance(decoded_data, dict):
                        stats = ZmqMetricsStats.from_dict(decoded_data)
                        print(
                            f"[Msg #{message_count}] [Engine: {stats.engine_id or 'N/A'}] "
                            f"Running: {stats.num_requests_running} | "
                            f"Waiting: {stats.num_requests_waiting} | "
                            f"KV Cache Usage: {stats.kv_cache_usage_perc:.2f}%"
                        )
                        if stats.cache_config_info:
                            print(f"  Cache Config: {stats.cache_config_info}")
                    else:
                        print(f"[Msg #{message_count}] Received raw message: {decoded_data}")
                except Exception as e:
                    print(f"[Msg #{message_count}] Failed to decode message: {e} | Raw bytes: {raw_msg[:50]!r}")

    except KeyboardInterrupt:
        print("\nStopping ZMQ subscriber.")
    finally:
        socket.close()
        context.term()


if __name__ == "__main__":
    main()
