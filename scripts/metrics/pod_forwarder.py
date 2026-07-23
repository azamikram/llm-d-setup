#!/usr/bin/env python3
"""Kubernetes pod discovery and port forwarding helper script."""

import argparse
import json
import subprocess
import sys
import time


def discover_pods(namespace: str, selector: str, pattern: str) -> list[dict[str, str]]:
    """Fetch matching running pod names and IPs using kubectl."""
    cmd = ["kubectl", "get", "pods", "-n", namespace, "-o", "json"]
    if selector:
        cmd.extend(["-l", selector])

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
    except Exception as e:
        print(f"Error fetching pods via kubectl: {e}", file=sys.stderr)
        return []

    pods = []
    for item in data.get("items", []):
        name = item["metadata"]["name"]
        status = item.get("status", {})
        phase = status.get("phase", "")
        pod_ip = status.get("podIP", "")

        if phase == "Running":
            if pattern and pattern not in name:
                continue
            pods.append({"name": name, "ip": pod_ip})

    return pods


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover model server pods, set up port-forwards, and optionally launch subscriber."
    )
    parser.add_argument(
        "-n",
        "--namespace",
        type=str,
        default="refresh-ns",
        help="Kubernetes namespace (default: refresh-ns)",
    )
    parser.add_argument(
        "-l",
        "--selector",
        type=str,
        default="llm-d.ai/role=decode",
        help="Kubernetes label selector (default: llm-d.ai/role=decode)",
    )
    parser.add_argument(
        "--pattern",
        type=str,
        default="vllm-decode",
        help="Pod name pattern filter (default: vllm-decode)",
    )
    parser.add_argument(
        "--remote-port",
        type=int,
        default=5556,
        help="Remote ZMQ port on pods (default: 5556)",
    )
    parser.add_argument(
        "--base-local-port",
        type=int,
        default=15556,
        help="Starting local port for kubectl port-forwarding (default: 15556)",
    )
    parser.add_argument(
        "--run-subscriber",
        action="store_true",
        help="Automatically launch subscribe_zmq_metrics.py with forwarded endpoints",
    )
    args = parser.parse_args()

    print(f"Discovering model server pods in namespace '{args.namespace}'...")
    pods = discover_pods(args.namespace, args.selector, args.pattern)

    if not pods:
        print("No matching running pods found!", file=sys.stderr)
        sys.exit(1)

    print(f"Discovered {len(pods)} pod(s):")
    for p in pods:
        print(f"  - {p['name']} (IP: {p['ip']})")

    pf_processes = []
    local_hosts = []

    print("\nSetting up kubectl port-forwards...")
    for i, p in enumerate(pods):
        local_port = args.base_local_port + i
        host_str = f"127.0.0.1:{local_port}"
        local_hosts.append(host_str)

        pf_cmd = [
            "kubectl",
            "port-forward",
            "-n",
            args.namespace,
            f"pod/{p['name']}",
            f"{local_port}:{args.remote_port}",
        ]
        proc = subprocess.Popen(
            pf_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        pf_processes.append(proc)
        print(f"  - Port forward {host_str} -> {p['name']}:{args.remote_port}")

    time.sleep(1.5)

    if args.run_subscriber:
        sub_cmd = [sys.executable, "subscribe_zmq_metrics.py", "--hosts"] + local_hosts
        try:
            subprocess.run(sub_cmd)
        except KeyboardInterrupt:
            pass
        finally:
            for proc in pf_processes:
                proc.terminate()
                proc.wait()
    else:
        print("\nPort forwarding established. Pass endpoints to subscriber script:")
        print(f"  python3 subscribe_zmq_metrics.py --hosts {' '.join(local_hosts)}")
        print("\nPress Ctrl+C to stop port forwarding.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nStopping port forwards.")
        finally:
            for proc in pf_processes:
                proc.terminate()
                proc.wait()


if __name__ == "__main__":
    main()
