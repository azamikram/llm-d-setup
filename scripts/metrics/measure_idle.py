#!/usr/bin/env python3
import os
import sys
import time
import subprocess
import re
import urllib.request
import urllib.parse
import urllib.error
import json

# Add parent directory to path to import from run_interval_sweep
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
from run_interval_sweep import load_project_env, generate_dynamic_epp_values

_gmp_token_cache = {"token": None}

def get_gmp_token():
    if _gmp_token_cache["token"] is None:
        token = None
        try:
            token = subprocess.check_output(
                ["gcloud", "auth", "application-default", "print-access-token"],
                stderr=subprocess.DEVNULL,
            ).decode().strip()
        except Exception as e:
            try:
                token = subprocess.check_output(
                    ["gcloud", "auth", "print-access-token"],
                    stderr=subprocess.DEVNULL,
                ).decode().strip()
            except Exception as e2:
                print(f"Warning: Could not get gcloud token (ADC or personal): {e2}", file=sys.stderr)
                print("GMP metric queries will be skipped. Ensure you have run: gcloud auth application-default login", file=sys.stderr)
        _gmp_token_cache["token"] = token or ""
    return _gmp_token_cache["token"]

def gmp_query(project, query, eval_time):
    token = get_gmp_token()
    if not token:
        raise RuntimeError("Failed to obtain gcloud authentication token for GMP query. Ensure you have run: gcloud auth application-default login")
    
    gmp_url = f"https://monitoring.googleapis.com/v1/projects/{project}/location/global/prometheus/api/v1/query"
    params = urllib.parse.urlencode({"query": query, "time": str(int(eval_time))})
    req = urllib.request.Request(
        f"{gmp_url}?{params}",
        headers={"Authorization": f"Bearer {token}"},
    )
    
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.loads(r.read())
        result = payload.get("data", {}).get("result", [])
        if not result:
            return 0.0
        return float(result[0]["value"][1])
    except Exception as e:
        print(f"Error: GMP query failed: {e}", file=sys.stderr)
        raise

def deploy_epp(setup_dir, usecase_name, temp_epp_filename, namespace, release, version):
    print(f"   Upgrading EPP Helm release '{release}' with config: {temp_epp_filename}...")
    helm_cmd = [
        "helm", "upgrade", release,
        "oci://registry.k8s.io/gateway-api-inference-extension/charts/standalone",
        "-f", temp_epp_filename,
        "-n", namespace,
        "--version", version
    ]
    subprocess.run(helm_cmd, cwd=setup_dir, check=True, stdout=subprocess.DEVNULL)
    
    print("   Force restarting EPP deployment to apply changes...")
    restart_cmd = ["kubectl", "rollout", "restart", f"deployment/{release}-epp", "-n", namespace]
    subprocess.run(restart_cmd, check=True, stdout=subprocess.DEVNULL)
    
    print("   Waiting for EPP rollout to complete...")
    status_cmd = ["kubectl", "rollout", "status", f"deployment/{release}-epp", "-n", namespace]
    subprocess.run(status_cmd, check=True, stdout=subprocess.DEVNULL)

def main():
    import argparse
    setup_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    project_env = load_project_env(setup_dir)
    
    parser = argparse.ArgumentParser(description="Measure EPP and vLLM idle CPU.")
    parser.add_argument("--project", default=project_env.get("PROJECT"), help="GCP Project ID")
    parser.add_argument("--namespace", default=project_env.get("NAMESPACE", "refresh-ns"), help="Kubernetes namespace")
    parser.add_argument("--release", default=project_env.get("RELEASE_NAME", "custom"), help="Helm release name")
    parser.add_argument("--version", default=project_env.get("GAIE_VERSION", "v1.5.0"), help="GAIE version")
    
    args = parser.parse_args()
    
    project = args.project
    namespace = args.namespace
    release = args.release
    version = args.version
    base_epp_config = "configs/epp/values-metric_refresh.yaml"
    
    if not project:
        print("Error: Project ID must be specified (via configs/project.env or --project)", file=sys.stderr)
        sys.exit(1)
        
    print("==================================================================")
    print("🕵️  EPP & vLLM IDLE CPU MEASUREMENT TOOL (QPS = 0)")
    print(f"   Namespace:   {namespace}")
    print(f"   GCP Project: {project}")
    print("==================================================================")
    
    intervals = [400, 6]
    results = {}
    
    base_epp_abs = os.path.abspath(os.path.join(setup_dir, base_epp_config))
    
    try:
        for interval in intervals:
            print(f"\n⚙️  Configuring EPP for {interval}ms refresh interval...")
            usecase_name = f"metric_refresh_{namespace}_{interval}"
            temp_epp_filename = os.path.join(setup_dir, "configs", "epp", f"values-{usecase_name}.yaml")
            
            # Generate config and deploy
            generate_dynamic_epp_values(base_epp_abs, interval, temp_epp_filename)
            deploy_epp(setup_dir, usecase_name, temp_epp_filename, namespace, release, version)
            
            # Clean up temp file immediately after deploy
            if os.path.exists(temp_epp_filename):
                os.remove(temp_epp_filename)
                
            # Wait for system to settle and collect idle metrics
            wait_time = 60
            print(f"   Waiting {wait_time}s for idle metrics to accumulate in Prometheus...")
            time.sleep(wait_time)
            
            print("   Querying Prometheus for idle CPU usage (60s window)...")
            eval_time = int(time.time())
            
            q_epp_cpu = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"epp\"}}[60s])) * 1000"
            q_epp_envoy_cpu = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"envoy-sidecar\", pod=~\".*-epp-.*\"}}[60s])) * 1000"
            q_vllm_cpu = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"modelserver\"}}[60s])) * 1000"
            
            epp_cpu = gmp_query(project, q_epp_cpu, eval_time)
            epp_envoy = gmp_query(project, q_epp_envoy_cpu, eval_time)
            vllm_cpu = gmp_query(project, q_vllm_cpu, eval_time)
            
            results[interval] = {
                "EPP CPU": epp_cpu,
                "EPP Envoy CPU": epp_envoy,
                "vLLM CPU": vllm_cpu
            }
            
            print(f"   Results for {interval}ms (Idle):")
            print(f"     EPP CPU:       {epp_cpu:.1f} mcores")
            print(f"     EPP Envoy CPU: {epp_envoy:.1f} mcores")
            print(f"     vLLM CPU:      {vllm_cpu:.1f} mcores")
            
    except Exception as e:
        print(f"\n❌ Error during measurement: {e}", file=sys.stderr)
        sys.exit(1)
        
    print("\n==================================================================")
    print("📊 FINAL IDLE CPU SUMMARY TABLE (QPS = 0)")
    print("==================================================================")
    print(f"{'Interval (ms)':<15} | {'EPP CPU (mc)':<15} | {'EPP Envoy CPU (mc)':<20} | {'vLLM CPU (mc)':<15}")
    print("-" * 75)
    for interval in intervals:
        r = results[interval]
        print(f"{interval:<15} | {r['EPP CPU']:<15.1f} | {r['EPP Envoy CPU']:<20.1f} | {r['vLLM CPU']:<15.1f}")
    print("==================================================================")
    print("* Note: 'mc' = mcores (1000m = 1 CPU core).")
    print("You can now plot these points as QPS = 0 on your CPU scaling charts!")

if __name__ == "__main__":
    main()
