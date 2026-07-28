# ZeroMQ Metrics Integration: Architecture, Evaluation, and Design

This document provides a comprehensive design, architecture breakdown, trade-off analysis, and empirical evaluation of the ZeroMQ (ZMQ) metrics streaming system implemented across **vLLM** (the publisher) and the **Endpoint Picker (EPP) router** (the subscriber).

---

# Section 1: Goal

The primary goal of this paper is to evaluate and document the transition from a traditional HTTP-based polling (pull) telemetry model to an asynchronous ZeroMQ (ZMQ) streaming (push) model for transmitting real-time operational metrics between model-serving pods (running vLLM) and the Endpoint Picker (EPP) router.

Specifically, this document aims to:
1. **Identify and Quantify the Bottlenecks of HTTP Polling**: Demonstrate how network overhead, TCP connection setup, and fixed-interval polling quantization degrade router telemetry freshness and trigger severe queue herding under high-rate burst workloads.
2. **Detail the Architectural Design of ZMQ Metrics Streaming**: Present the end-to-end push-based streaming architecture, including non-blocking asynchronous serialization on vLLM publisher threads, queue coalescing to prevent buffer congestion, and lightweight binary `msgpack` decoding in the EPP router.
3. **Compare Transport Protocol Trade-offs**: Detail the design rationale behind selecting ZMQ over gRPC for low-overhead, point-to-point telemetry streaming in high-throughput inference routing environments.
4. **Empirically Validate Performance and Resource Improvements**: Provide comprehensive empirical data demonstrating how step-aligned telemetry streaming reduces tail request latency (P99 TTFT and End-to-End latency), increases cluster token throughput, and reduces router CPU overhead.

---

# Section 2: Motivation

Efficient inference routing in Large Language Model (LLM) serving clusters requires the router to maintain accurate, real-time visibility into the operational state of every backend serving pod. Metrics such as running request counts, waiting queue depths, and Key-Value (KV) cache utilization dictate critical routing decisions—such as balancing queue lengths across pods or routing prompts to pods with warm KV cache prefixes. 

However, traditional pull-based HTTP polling fails to scale under high-rate inference workloads, creating severe routing inefficiencies, telemetry stalls, and resource waste.

---

## 2.1 The Bottleneck of HTTP Polling (Pull Model)

In conventional scheduling architectures, the Endpoint Picker (EPP) router collects telemetry by periodically issuing HTTP GET requests to each serving pod's `/metrics` endpoint. Under default configurations, EPP operates with a 50 ms polling ticker.

To achieve lower scheduling delays and maintain fresh telemetry under tight Service Level Agreements (SLAs), engineers naturally attempt to tighten this polling interval (e.g., lowering the refresh ticker from 50 ms down to 25 ms or 6 ms). The core rationale is straightforward: polling more frequently should theoretically supply fresher queue depth visibility and enable better routing choices.

Paradoxically, empirical testing reveals that **lowering the polling interval actually increases user-facing latency (specifically Time to First Token [TTFT] and End-to-End latency)**. 

Further investigation into this degradation revealed that lowering the polling ticker actually **increases the time between consecutive metric updates received by the router**. As illustrated in the update delay distribution (Figure 2.1), tightening the polling interval introduces severe update jitter and telemetry stalls:
*   **At 50 ms Polling Interval**: Metric updates arrive relatively predictably around the 50 ms clock tick.
*   **At 25 ms Polling Interval**: Update latency exhibits visible jitter, with P95 update propagation delay drifting to **28 ms**.
*   **At 6 ms Polling Interval**: Telemetry transport completely collapses. The P95 update delay spikes to **131.8 ms**, with peak recorded update delays reaching **798.9 ms** in extreme cases—resulting in near-permanent telemetry stalls.

```
                  METRIC UPDATE DELAY CDF (POLLING TICKER SWEEP)
  Delay (ms) +-------------------------------------------------------------------+
             |                               /  50ms Polling Ticker              |
         800 |                              /   25ms Polling Ticker              |
             |                             /    6ms Polling Ticker (Spikes >130ms)|
         131 |                            /  /                                   |
             |                           /  /                                    |
          28 |                          /  /                                     |
             |                         /  /                                      |
           0 +------------------------/--/---------------------------------------+
             0ms               50ms   100ms   150ms   200ms...             800ms
```

*Figure 2.1: Cumulative Distribution Function (CDF) of telemetry update delays when tightening the HTTP polling ticker.*

### 2.1.1 Why Polling More Frequently Degrades Telemetry Freshness
This unexpected degradation occurs because tightening the polling ticker amplifies network and CPU overhead exponentially:
1.  **Transport & Connection Overhead**: Each individual status check generates a full HTTP request requiring TCP connection negotiation, HTTP header parsing, and string-to-struct metric parsing on both the router and serving pods.
2.  **Server Thread Contention**: Bombarding model-serving pods with hundreds of HTTP status checks per second forces vLLM's CPU server threads to waste cycles handling metrics requests, directly competing for CPU time with vLLM's core GPU execution and scheduling loops.
3.  **Network Queue Flooding**: At high polling frequencies across multiple pods, the router's network interfaces become flooded with thousands of in-flight HTTP requests per second. Packet queues build up in network buffers, creating severe bufferbloat that delays metric responses far beyond the intended polling period.

---

## 2.2 Mismatch Between Fixed Polling Tickers and Step Execution

A fundamental architectural mismatch exists between fixed-time polling tickers and the event-driven execution of LLM serving engines. In engines like vLLM, internal operational metrics—such as running request counts, waiting queue depths, and KV cache utilization—mutate exclusively at **iteration boundaries**, which occur when the GPU completes a prefill or decode step. Between iteration boundaries, the engine's internal state remains completely static, meaning no new telemetry data exists to be collected.

Because HTTP polling operates on a fixed clock independent of GPU step execution, the majority of status checks fetch unmutated state. Our 50 ms polling baseline measurements show that **95.4% of all HTTP poll messages received at the router over a full run (and 81.7% during active request processing) were completely redundant duplicates** returning unchanged queue counts. During long prompt prefills taking 200 ms to 500 ms on the GPU, a 50 ms HTTP ticker polls the pod up to 9 times in a row, fetching duplicate snapshots and wasting router CPU and network bandwidth. Conversely, during fast decode iterations taking ~20 ms per step, a 50 ms HTTP ticker updates far too slowly, missing every second decode step and leaving the router behind actual engine state.

---

## 2.3 Telemetry Staleness Under Bursty Traffic

Real-world inference workloads are inherently bursty, characterized by sharp spikes where hundreds of requests arrive within a single second. To maximize cluster throughput, the router must distribute incoming requests dynamically based on real-time pod capacity.

However, when bursty traffic meets stale polling telemetry, the router is forced to make scheduling decisions based on outdated state. If 15 requests arrive within a 50 ms polling window, the router evaluates all 15 requests against the exact same stale metric snapshot, repeatedly routing them to whichever pod appeared least loaded at the last poll. 

This causes the router to over-route requests to loaded pods before receiving an update showing that their queues have filled up. The resulting queue imbalance leaves some pods idle while severely overloading others, which directly inflates pre-execution queue wait times and degrades TTFT. (We formally trace this routing phenomenon, termed *chunked herding*, in Section 5.5.)

---

## 2.4 Requirements for an Asynchronous Streaming Solution

To eliminate polling bottlenecks, eliminate telemetry redundancy, and handle bursty workloads effectively, the telemetry layer must meet four core requirements:
1.  **Push-Based Asynchronous Broadcasting**: Serving pods must push state snapshots automatically upon completing scheduling iterations, eliminating router-initiated HTTP requests.
2.  **Zero Connection Overhead**: Point-to-point connections must use a long-lived, persistent TCP socket that avoids per-check handshakes and HTTP header formatting.
3.  **Queue Coalescing (Freshness Over History)**: If network congestion or router processing falls behind, the publisher thread must drop intermediate frames and retain only the latest state snapshot. The router only cares about the pod's current state, not historical queue backlogs.
4.  **Low-Overhead Serialization**: Telemetry payloads must use compact binary encoding (e.g., `msgpack`) to minimize CPU serialization cost on both publisher and subscriber.

---

# Section 3: Architectural Trade-Offs: gRPC vs. ZeroMQ

When transitioning from periodic polling to push-based telemetry streaming, selecting the appropriate network transport protocol is critical. In cloud-native Kubernetes environments, gRPC (operating over HTTP/2 with Protocol Buffers) is widely considered the standard protocol for microservice streaming. 

Initially, our design hypothesis favored gRPC streaming due to its strong typing, built-in code generation across Go and Python, and seamless integration with container orchestration frameworks. However, deeper analysis and micro-benchmarking revealed that gRPC introduces protocol overheads and flow-control behaviors that conflict with the real-time requirements of inference routing. 

This section details the technical evaluation and empirical comparison that led us to select **ZeroMQ (ZMQ)** over gRPC for metrics streaming.

---

## 3.1 The Appeal and Limitations of gRPC Streaming

gRPC provides bidirectional streaming over HTTP/2 connections, making it an attractive candidate for streaming telemetry. Under a gRPC architecture, each vLLM model-serving pod would act as a gRPC server (or client) establishing a persistent streaming RPC to the EPP router, pushing state updates whenever internal metrics change.

### 3.1.1 The Backlog Problem (Flow Control vs. Metric Freshness)
The fundamental incompatibility between gRPC streaming and inference routing lies in **stream queueing behavior**:

1.  **HTTP/2 Flow Control and Backpressure**: gRPC enforces HTTP/2 flow control windows to guarantee reliable, ordered delivery of every stream message. If the EPP router experiences a brief CPU spike or network slowdown, gRPC buffers unread telemetry frames in stream queues.
2.  **Historical Backlog vs. Latest Snapshot**: Inference routing requires **freshness over history**. The router only cares about a pod's *current* queue depth and KV cache utilization at the exact moment a scheduling decision is made. It has zero use for intermediate historical state transitions. Under heavy traffic bursts, gRPC's ordered stream buffering forces the router to process a backlog of stale historical updates before reaching the current snapshot, defeating the purpose of real-time streaming.

### 3.1.2 Serialization and Threading Overhead
In high-frequency telemetry push, CPU overhead on the model-serving pod must be minimized so telemetry operations do not starve the GPU scheduler:
*   **Protobuf Overhead**: Serializing dataclasses into Protocol Buffer frames in Python introduces non-trivial CPU overhead due to Protobuf object instantiation and field validation.
*   **gRPC Event Loop**: Running a full gRPC server stack inside vLLM requires managing an additional HTTP/2 event loop and gRPC thread pool, introducing memory overhead and CPU contention with vLLM's main Python process.

---

## 3.2 The Case for ZeroMQ (ZMQ) Metrics Streaming

ZeroMQ is a lightweight, high-performance messaging library operating directly over raw TCP sockets (`tcp://<pod_ip>:5556`). By pairing a `zmq.PUB` socket on the vLLM publisher with a `zmq.SUB` socket on the EPP router subscriber, ZMQ provides an ideal foundation for low-latency state broadcasting.

### 3.2.1 Publisher-Side Queue Coalescing
ZMQ allows us to implement **publisher-side queue coalescing** on a dedicated daemon thread (`zmq-metrics-publisher`) inside vLLM. 

When vLLM completes a GPU step, it pushes the new state snapshot to an internal thread queue. Before writing to the ZMQ socket, the publisher thread aggressively drains the queue:
```python
# Drain queue to drop intermediate frames and retain only the latest snapshot
latest_msg = msg
try:
    while True:
        next_item = self.queue.get_nowait()
        if next_item is None:  # Shutdown signal
            return
        latest_msg = next_item
except queue.Empty:
    pass
```
If vLLM steps faster than the network can transmit—or if EPP falls behind—queue coalescing instantly drops intermediate historical frames. This guarantees that the ZMQ socket *only* transmits the freshest state snapshot, preventing stream backpressure and eliminating historical queue backlogs.

### 3.2.2 Serialization Efficiency (`msgpack` via `msgspec`)
Instead of Protocol Buffers, the ZMQ publisher uses the highly optimized `msgspec` Python library to serialize telemetry dataclasses directly into binary Msgpack format. Msgpack encoding is significantly faster than Protobuf in Python and generates smaller binary payloads, reducing CPU overhead on vLLM's publisher thread and enabling direct struct decoding in Go on the EPP router.

---

## 3.3 Empirical Inter-Arrival Delay Benchmark (gRPC vs. ZMQ)

To evaluate transport latency under varying workloads, we conducted a micro-benchmark measuring the **inter-arrival time** (the delay between consecutive message arrivals at the router) while sweeping the message transmission frequency from sub-millisecond rates up to 50 ms intervals.

```
                   INTER-ARRIVAL UPDATE DELAY VS. MESSAGE FREQUENCY
  Delay (ms) +-----------------------------------------------------------+
             |                                                           |
     High    |     /-- gRPC (Stream Backlog & Protobuf Overhead)         |
     Delay   |    /                                                      |
             |   /   /--- ZMQ (Lightweight Stack & Msgpack)              |
             |  /   /                                                    |
             | /   /      Both converge at lower frequencies             |
     Low     |/---/---------------------------------------------\        |
     Delay   +-----------------------------------------------------------+
             < 1ms              10ms               30ms            50ms
                              Message Transmission Frequency
```

*Figure 3.1: Conceptual illustration of Mean and P99 Inter-Arrival Time for gRPC vs. ZMQ across message transmission frequencies.*

As illustrated in Figure 3.1, empirical evaluation demonstrates distinct transport behaviors across frequency regimes:

1.  **Extreme High Frequency (< 1 ms)**: Under sub-millisecond transmission rates, ZMQ significantly decreases inter-arrival update delay compared to gRPC. Under extreme frequencies, gRPC's HTTP/2 stream queues and Protobuf serialization back up, inflating average update delay at the receiver. ZMQ's lightweight socket layer handles rapid frame emissions without queue buildup.
2.  **Tail Latency at High Frequency (P99)**: At the 99th percentile, both gRPC and ZMQ experience elevated tail update delays under extreme burst rates. This tail delay is driven by underlying OS kernel socket buffering and network stack unreliability under heavy packet pressure.
3.  **Low Frequency Convergence**: As the message transmission frequency decreases (e.g., 10 ms to 50 ms intervals), average update delays for both protocols converge toward the physical sending interval. However, **ZMQ consistently maintains a lower inter-message delay than gRPC across all frequencies** owing to its fast `msgpack` binary serialization and lightweight protocol stack.

---

## 3.4 Protocol Comparison Summary

Table 3.1 summarizes the architectural differences between gRPC streaming and ZMQ metrics streaming for telemetry collection.

### Table 3.1: Protocol Comparison for Real-Time Telemetry Streaming

| Feature / Dimension | gRPC Streaming (HTTP/2) | ZMQ Metrics Streaming (Push) |
| :--- | :--- | :--- |
| **Transport Layer** | HTTP/2 over TCP | Raw TCP persistent sockets (`tcp://<ip>:5556`) |
| **Delivery Guarantee** | Strict ordered stream delivery | Latest state snapshot (Coalesced) |
| **High-Frequency Inter-Arrival Delay** | Higher delay (Stream queue backlog) | **Significantly lower delay** |
| **Backpressure Behavior** | Buffers historical frames in stream queue | Aggressively drops intermediate stale frames |
| **Serialization** | Protocol Buffers (proto3) | Msgpack via `msgspec` (Binary) |
| **vLLM Overhead** | Requires full gRPC server stack & event loop | Single background daemon thread + `zmq.PUB` |
| **Router Overhead** | Stream handler per pod + gRPC frame parsing | Direct binary struct unmarshaling in Go |
| **Stream Resilience** | HTTP/2 stream reset & reconnect logic | Automatic exponential backoff reconnection (1s–30s) |

---

# Section 4: Proposed Architecture

This section details the end-to-end architecture, component design, and implementation nuances of the ZeroMQ (ZMQ) metrics streaming system implemented across **vLLM** (the publisher) and the **Endpoint Picker (EPP) router** (the subscriber).

---

## 4.1 End-to-End System Topology

The ZMQ metrics streaming architecture replaces periodic HTTP polling with point-to-point, asynchronous state broadcasting over long-lived TCP sockets.

```
+----------------------------------------------------+               +----------------------------------------------------+
|                      vLLM Pod                      |               |                     EPP Router                     |
|                                                    |               |                                                    |
|  +------------------+     +---------------------+  |               |  +---------------------+     +------------------+  |
|  |   vLLM Engine    |---->|   ZmqStatLogger     |  |               |  |    ZMQDataSource    |---->|   ZMQExtractor   |  |
|  | (Scheduling Step)|     | (StatLoggerManager) |  |               |  | (StreamingDispatch) |     | (Msgpack Decode) |  |
|  +------------------+     +---------------------+  |               |  +---------------------+     +------------------+  |
|                                      |             |               |             ^                         |            |
|                                      v             |               |             |                         v            |
|                           +---------------------+  |  TCP Stream   |             |              +--------------------+  |
|                           |   Publisher Thread  |==|===============|=============+              | Endpoint State     |  |
|                           |  (Queue Coalescing) |  |  Port 5556    |                            | Cache (Scoring)    |  |
|                           +---------------------+  |               |                            +--------------------+  |
+----------------------------------------------------+               +----------------------------------------------------+
```

*Figure 4.1: End-to-end point-to-point metrics streaming topology between vLLM and EPP.*

1.  **Publisher (vLLM Pod)**: As vLLM completes GPU scheduling iterations, metric state snapshots are passed to a telemetry logger (`ZmqStatLogger`). A dedicated background thread drains the queue using **queue coalescing** and broadcasts binary `msgpack` snapshots over a ZeroMQ PUB socket (`tcp://0.0.0.0:5556`).
2.  **Subscriber (EPP Router)**: The EPP router maintains persistent ZMQ SUB socket connections (`tcp://<pod_ip>:5556`) to every active serving pod. Incoming byte streams are decoded directly into endpoint state blocks, supplying real-time queue depth and KV cache affinity metrics to EPP's scoring plugins.

---

## 4.2 vLLM Publisher Design (`vllm/v1/metrics/loggers.py`)

The publisher component is implemented as a vLLM telemetry logger (`ZmqStatLogger`) registered under the `StatLoggerManager`.

### 4.2.1 Non-Blocking Daemon Publisher Thread
To ensure telemetry processing never interferes with model inference or GPU kernel execution, metrics serialization and network transmission are delegated to a dedicated background daemon thread (`zmq-metrics-publisher`). When vLLM's main thread completes a step, it enqueues a lightweight telemetry snapshot object into an internal thread queue and immediately returns to engine execution.

### 4.2.2 Publisher-Side Queue Coalescing (Freshness Guarantee)
If vLLM completes scheduling steps faster than the network can transmit—or if the router experiences temporary processing lag—telemetry snapshots accumulate in the thread queue. Because the router requires the freshest available state snapshot rather than historical queue backlogs, the publisher thread aggressively drains the queue before writing to the socket:

```python
# Drain intermediate frames to retain only the latest state snapshot
latest_msg = msg
try:
    while True:
        next_item = self.queue.get_nowait()
        if next_item is None:  # Shutdown signal
            return
        latest_msg = next_item
except queue.Empty:
    pass
```

Queue coalescing guarantees that intermediate historical frames are silently dropped during backlog conditions. The ZMQ socket *only* transmits the most up-to-date snapshot, eliminating stream backpressure and historical lag.

### 4.2.3 High-Performance Binary Serialization (`msgspec`)
Telemetry dataclasses (`ZmqMetricsStats`) are serialized into binary Msgpack format using Python's high-performance `msgspec` library. Msgspec achieves near-C-level serialization speeds, minimizing CPU footprint on vLLM's background thread and producing compact payloads for network transport.

---

## 4.3 EPP Router Subscriber Design (`llm-d-router`)

On the subscriber side, the EPP datalayer framework employs a decoupled **Dispatcher-Extractor** pattern:
*   **`ZMQDataSource`** (`pkg/epp/framework/plugins/datalayer/source/zmqmetrics/datasource.go`): The `StreamingDispatcher` component that manages ZMQ socket lifecycles and handles connection events.
*   **`ZMQExtractor`** (`pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics/extractor.go`): The `StreamingExtractor` component that decodes raw binary `msgpack` bytes into Go metric structs and updates the router's endpoint state cache.

### 4.3.1 Point-to-Point Direct Addressing
EPP maintains 1-to-1 direct TCP connections to each serving pod IP (`tcp://<pod_ip>:5556`). Because connections are established directly to specific endpoints, EPP subscribes to all topics (`zmq4.OptionSubscribe, ""`) and safely assumes that all binary frames arriving on a given socket belong to that specific pod.

### 4.3.2 Exponential Reconnect Backoff
To handle pod restarts, network drops, or container rescheduling without data loss, `ZMQDataSource` executes a connection loop with exponential backoff:

```go
// Persistent connection loop with exponential backoff (1s to 30s)
backoff := 1 * time.Second
maxBackoff := 30 * time.Second

for {
    if ctx.Err() != nil {
        return nil
    }
    if err := s.stream(ctx, address, ep); err != nil {
        select {
        case <-ctx.Done():
            return nil
        case <-time.After(backoff):
            backoff *= 2
            if backoff > maxBackoff {
                backoff = maxBackoff
            }
        }
    } else {
        backoff = 1 * time.Second // Reset backoff on successful stream
    }
}
```

If a connection fails, `ZMQDataSource` retries connection attempts automatically, doubling the sleep interval up to a 30-second cap until the pod becomes reachable.

### 4.3.3 Configuration Mutual Exclusion
Configuring both HTTP polling and ZMQ metrics streaming simultaneously is prohibited. The router's configuration loader dynamically detects whether `zmq-metrics-data-source` is active. If enabled, EPP automatically suppresses the default HTTP polling engine, preventing duplicate metric ingestion and eliminating unnecessary network polling traffic.

---

# Section 5: Evaluation and Empirical Results

This section presents an empirical evaluation comparing **HTTP Polling (Pull)** against **ZeroMQ (ZMQ) Streaming (Push)** for routing telemetry collection in the Endpoint Picker (EPP) router. The analysis traces how transport protocol mechanics influence telemetry freshness, router decision-making, load balancing, resource overhead, and end-to-end user latency.

---

## 5.1 Experimental Setup and Methodology

### 5.1.1 Infrastructure Configuration
The evaluation environment comprised an EPP router proxying inference traffic to a backend cluster of three model-serving pods—designated as **Pod 1**, **Pod 2**, and **Pod 3**—each running vLLM with the `Qwen/Qwen3-32B` model. The router employed a multi-factor scoring profile combining queue depth, KV cache utilization, prefix cache matching, and LRU eviction metrics to select optimal endpoints for incoming requests.

Two telemetry collection architectures were evaluated under identical scheduling configurations:
*   **HTTP Polling Baseline (Pull)**: The EPP router periodically polled each pod's `/metrics` HTTP endpoint at a fixed interval of **50 ms**.
*   **ZMQ Streaming Implementation (Push)**: Each serving pod pushed state snapshots over a long-lived ZeroMQ TCP socket (`port 5556`) upon completing GPU scheduling iterations. A dedicated publisher thread in vLLM managed serialization using `msgpack` and applied queue coalescing to drop intermediate frames during engine backlog, ensuring the router always received the latest snapshot.

### 5.1.2 Workload Profile
The system was evaluated using an **inference-perf** benchmark generating a burst workload with a shared prefix (`spike_shared_prefix`):
*   **Total Volume**: 300 requests injected in a single burst at a target rate of 300 QPS (all requests submitted within approximately one second).
*   **Request Size**: 6,000 input tokens per request (consisting of a 1,000-token system prompt shared across all requests and a 5,000-token unique prompt).
*   **Response Size**: 100 output tokens generated per request.
*   **Client Concurrency**: 32 benchmark worker threads operating with a maximum concurrency cap of 100.
*   **Execution Phases**: Each benchmark run consists of a brief 1-request warmup phase followed immediately by the primary 300-request burst execution phase. All evaluations in this section focus strictly on the burst execution phase.

### 5.1.3 Test Repetitions and Aggregation Methodology
To capture system variance, the benchmark was repeated for **three independent runs** under each configuration. 

Data throughout this section is aggregated and presented using the following rules:
*   **Macro Metrics (Tables 5.1, 5.2, and 5.3)**: Values are reported as the **mean ± standard deviation across all 3 runs**.
*   **Latency CDFs (Figure 5.1)**: Curves are plotted using data from **Run 2**, selected as the median representative run to avoid selecting extreme outliers.
*   **Routing Timeline Traces**: Chronological request progression traces in Section 5.5 are drawn from **Run 1** to provide a step-by-step examination of initial burst handling.
*   **Active Window Filtering**: Queue depth metrics and message counts in Section 5.4 and Section 5.5 are filtered to the **active burst processing window**—spanning from the arrival of the second request to the completion of the final generated token—eliminating idle setup and teardown artifacts.

---

## 5.2 Macro System Performance and Efficiency

Replacing periodic HTTP polling with event-driven ZMQ streaming delivers substantial improvements in overall token throughput and router resource efficiency while slightly increasing serving pod GPU utilization.

### Table 5.1: Macro System Metrics Comparison (Mean ± Std Dev across 3 runs)

| Metric | HTTP Baseline (Polling) | ZMQ Streaming (Push) | Difference (%) |
| :--- | :---: | :---: | :---: |
| **Total Token Throughput (tokens/s)** | 31,177.00 ± 796.98 | 36,924.81 ± 1,299.37 | **+18.44%** |
| **EPP Router CPU Usage (mcores)** | 324.87 ± 6.33 | 115.30 ± 12.05 | **-64.51%** |
| **vLLM Engine CPU Usage (mcores)** | 2,171.91 ± 76.30 | 2,256.56 ± 79.80 | +3.90% |
| **EPP Scheduling Decision Latency P90 (ms)** | 1.70 ± 0.13 | 1.50 ± 0.17 | **-11.58%** |

Total token throughput increased by **18.44%** under ZMQ streaming, rising from 31,177 tokens/s to 36,925 tokens/s. This throughput gain occurred because requests were distributed more evenly across serving pods, preventing individual pod queues from bottlenecking the overall batch generation rate.

Concurrently, CPU consumption on the EPP router decreased by **64.51%**, falling from 324.87 mcores to 115.30 mcores. Under HTTP polling, the router constantly executed string formatting, HTTP header parsing, and request handler setup for periodic status checks. ZMQ eliminated this polling overhead by streaming compact, binary `msgpack` frames directly over persistent TCP connections. 

This reduction in transport parsing overhead directly lowered the **EPP Scheduling Decision Latency P90** by **11.58%** (from 1.70 ms to 1.50 ms). Scheduling decision latency measures the processing time spent inside EPP's routing filter to parse headers, evaluate scoring plugins, select a target endpoint, and return a routing decision to Envoy.

CPU usage on the vLLM serving pods increased marginally by **3.90%** (from 2,171.91 mcores to 2,256.56 mcores). This minor increase occurs because better load balancing reduced queue bottlenecks, allowing the GPUs to spend a larger fraction of the benchmark window actively generating tokens rather than waiting. When normalized against output volume, vLLM CPU cost per generated token actually improved by **12.34%**—dropping from 0.0697 mcores per token/s under HTTP polling to 0.0611 mcores per token/s under ZMQ streaming.

---

## 5.3 Request Latency and Tail Distributions

The primary user-facing impact of telemetry transport optimization manifests in reduced request waiting times prior to execution, particularly at high percentiles.

### Table 5.2: Request Latency Comparison (Mean ± Std Dev across 3 runs)

| Metric | HTTP Baseline (Polling) | ZMQ Streaming (Push) | Difference (%) |
| :--- | :---: | :---: | :---: |
| **Time to First Token (TTFT) P50 (s)** | 21.26 ± 0.41 | 19.45 ± 0.01 | **-8.52%** |
| **Time to First Token (TTFT) P90 (s)** | 45.88 ± 0.44 | 38.98 ± 0.36 | **-15.05%** |
| **Time to First Token (TTFT) P99 (s)** | 54.92 ± 2.19 | 46.02 ± 2.21 | **-16.20%** |
| **Mean Time to First Token (s)** | 22.74 ± 0.18 | 19.90 ± 0.08 | **-12.47%** |
| **Time Per Output Token (TPOT) P50 (ms)** | 78.56 ± 0.10 | 78.49 ± 0.04 | -0.09% |
| **Time Per Output Token (TPOT) P90 (ms)** | 84.54 ± 0.20 | 84.72 ± 0.16 | +0.22% |
| **Time Per Output Token (TPOT) P99 (ms)** | 105.16 ± 0.36 | 105.51 ± 0.30 | +0.33% |
| **End-to-End Latency P50 (s)** | 29.15 ± 0.41 | 26.32 ± 0.96 | **-9.71%** |
| **End-to-End Latency P90 (s)** | 52.84 ± 2.31 | 45.50 ± 0.84 | **-13.90%** |
| **End-to-End Latency P99 (s)** | 57.47 ± 2.05 | 48.74 ± 1.85 | **-15.18%** |
| **Mean End-to-End Latency (s)** | 30.07 ± 0.18 | 27.24 ± 0.07 | **-9.41%** |

As detailed in Table 5.2, ZMQ streaming achieved substantial reductions across all initial response metrics, improving P90 TTFT by **15.05%** and P99 TTFT by **16.20%** (reducing tail prompt wait times from 54.92s to 46.02s). End-to-end latency mirrored these gains, improving P99 latency by **15.18%**. 

Conversely, Time Per Output Token (TPOT) metrics remained unchanged across all percentiles. Because TPOT measures the interval between subsequent token emissions once execution has begun, it is governed purely by GPU compute speed during decode iterations. The latency gains are therefore concentrated entirely in the pre-execution phase.

![Latency CDF Comparison](latency_cdfs_comparison.png)

*Figure 5.1: Cumulative Distribution Functions (CDFs) of TTFT, TPOT, and End-to-End Latency for Run 2.*

Figure 5.1 illustrates this behavior across the full request distribution for Run 2. The TTFT and End-to-End Latency curves exhibit a consistent leftward shift under ZMQ streaming, with the divergence widening toward the upper tail. 

The cause-and-effect chain behind this latency reduction operates through the following sequence:
1.  ZMQ emits a telemetry update immediately when vLLM completes a scheduling step and mutates its internal state.
2.  The EPP router receives this state update instantly, enabling its scoring plugins to observe queue growth before making subsequent routing decisions.
3.  Informed scheduling prevents incoming requests from piling onto an already loaded pod, avoiding excessive queue accumulation.
4.  Preventing runaway queue growth directly eliminates pre-execution waiting time on the serving pods, producing significantly lower TTFT and End-to-End tail latency.

---

## 5.4 Telemetry Update Dynamics and the Jitter Paradox

To understand why ZMQ streaming enables superior routing decisions, one must examine how telemetry updates interact with vLLM's internal execution loop.

In vLLM, internal metrics—such as running request count, waiting queue depth, and KV cache allocation—are mutated exclusively at **iteration boundaries** (when the engine completes a prefill or decode step on the GPU). Between iteration boundaries, the engine's internal state remains completely static.

Under HTTP polling, the router requests metrics at a fixed **50 ms** clock interval regardless of GPU execution. Under ZMQ streaming, metrics are pushed asynchronously whenever an iteration step completes.

```
HTTP Polling (Fixed 50ms):
Time (ms):   0ms       50ms      100ms     150ms     200ms     250ms     300ms
            |---------|---------|---------|---------|---------|---------|
Updates:    Poll 1    Poll 2    Poll 3    Poll 4    Poll 5    Poll 6    Poll 7
State:      [State A] [State A] [State A] [State A] [State A] [State A] [State B (Step Done)]
            (Stale)   (Stale)   (Stale)   (Stale)   (Stale)   (Stale)   (Fresh)

ZMQ Streaming (Step-Driven Push):
Time (ms):   0ms                                                        290ms
            |----------------------------------------------------------|
Updates:    Push 1 (State A)                                           Push 2 (State B)
State:      (Fresh)                                                    (Fresh Immediately)
```

*Figure 5.2: Telemetry update behavior during a 290 ms GPU prefill step. HTTP polling executes 5 redundant polls returning identical stale state before fetching the updated state. ZMQ streaming pushes immediately when the step finishes.*

Comparing raw update message logs across the two transport protocols highlights a striking disparity in telemetry utility:

Over a full ~250-second benchmark run, HTTP polling generated approximately **15,200 total poll messages** per run across all pods. However, **95.4% of these messages (over 14,400 polls)** were exact duplicates returning unchanged queue depth and cache metrics. Even during the active burst processing window (~60 seconds), HTTP polling produced ~3,800 messages per run, of which **81.7% (~3,150 messages)** were redundant duplicates.

In contrast, ZMQ streaming generated only **1,570 to 1,658 total messages** per run over a full run—nearly ten times fewer messages than polling. Crucially, **80.5% to 84.7% of all ZMQ updates contained genuine state changes**. The remaining ~15% to 19% of ZMQ messages occurred during consecutive decode iteration steps where GPU steps completed every ~20 ms but queue depth counts happened to remain unchanged between steps.

This disparity explains the **Telemetry Jitter Paradox**: during the burst execution window, ZMQ streaming exhibited a mean update interval of **78.92 ms** and a P99 update delay of **514.40 ms**, whereas HTTP polling maintained a rigid **50.00 ms** update interval. 

Despite HTTP's lower update interval variance, ZMQ delivered far better routing performance. When a serving pod is executing a long prefill iteration (taking 200 ms to 500 ms for a 6,000-token prompt), HTTP's 50 ms polling ticks fetch the exact same stale metric snapshot up to 9 times in a row, flooding the router with redundant data while providing zero new information. Conversely, ZMQ refrains from sending updates during the prefill step and pushes immediately when the step finishes at 290 ms. During decode steps (~20 ms per step), ZMQ pushes every ~20 ms (P50 interval: 20.31 ms)—updating more than twice as fast as HTTP polling.

ZMQ streaming naturally synchronizes telemetry transmission with engine execution speed, supplying fresh state data precisely when changes occur while eliminating polling waste.

![Telemetry Inter-Arrival Delay CDF](telemetry_jitter_cdf.png)

*Figure 5.3: Cumulative Distribution Function (CDF) of telemetry inter-arrival delays during the burst execution window (Run 2).*

---

## 5.5 Routing Dynamics and Chunked Herding

The interaction between step-driven state changes and telemetry collection directly dictates how the router handles sudden traffic bursts.

Because vLLM state only updates when an iteration step finishes, the router's view of pod state remains static between step completions. Under high-rate burst conditions (300 QPS = 1 request every 3.3 ms), EPP processes dozens of incoming requests between state updates. Because fixed-interval HTTP polling either misses the step completion moment or fetches duplicate stale state during the 50 ms polling window, EPP experiences **chunked herding**: it repeatedly routes incoming requests to whichever pod appeared least loaded at the last update until a new state update arrives showing that pod is full.

### 5.5.1 Chronological Routing Timeline (Run 1 Trace)
Tracing all routing decisions during the first second of the burst execution phase in Run 1 illustrates how transport latency alters herding dynamics:

```
HTTP Polling Timeline (Run 1):
t=0.00s ------------------- t=0.420s -------------------------------- t=0.920s --------- t=1.00s
  |   Herd 1: 113 Requests    |           Herd 2: 150 Requests           |  Herd 3: 37 Reqs |
  +--------------------------->+------------------------------------------>+------------------>
  | Target: Pod 1             | Target: Pod 2                            | Target: Pod 3    |
                              ^ Poll update received (R=4, W=13)

ZMQ Streaming Timeline (Run 1):
t=0.00s ------------- t=0.372s -------------------------------------- t=0.860s --------- t=1.00s
  | Herd 1: 100 Reqs   |           Herd 2: 129 Requests              |  Herd 3: 71 Reqs |
  +------------------->+--------------------------------------------->+------------------>
  | Target: Pod 1      | Target: Pod 3                               | Target: Pod 2    |
                       ^ ZMQ push received (R=4, W=15)
```

*Figure 5.3: Chronological request herding sequence during the 1-second burst in Run 1.*

In the HTTP polling baseline, EPP routed requests 1 through 113 to **Pod 1**. At $t = 0.420\text{s}$, HTTP finally delivered a poll update showing **Pod 1**'s queue had risen (`R=4, W=13`), causing EPP to switch targets. EPP then routed requests 114 through 263 (150 requests) to **Pod 2**, before switching to **Pod 3** for the remaining 37 requests.

In the ZMQ streaming implementation, **Pod 1** completed an iteration step at $t = 0.372\text{s}$ and immediately pushed a state snapshot (`R=4, W=15`). EPP received this push **48 ms earlier** than HTTP's poll update. 

Because EPP observed **Pod 1**'s queue growth 48 ms sooner, it stopped routing to **Pod 1** after 100 requests (instead of 113). This 48 ms head start prevented 13 extra requests from piling onto **Pod 1**, which in turn reduced the size of the subsequent herd on **Pod 2** from 150 requests down to 129 requests.

### 5.5.2 Queue Balance and Imbalance Reduction
By cutting initial routing herds shorter, ZMQ streaming prevents extreme queue accumulation on any single serving pod.

### Table 5.3: Queue Depth Statistics Across Pods During Active Window

| Run / Metric | HTTP Polling Baseline | ZMQ Streaming Implementation | Difference (%) |
| :--- | :---: | :---: | :---: |
| **Run 1** | | | |
| -- Pod 1 Mean Queue (Max) | 46.27 ± 40.69 (Max: 112) | 44.03 ± 35.41 (Max: 99) | -4.84% |
| -- Pod 2 Mean Queue (Max) | 79.93 ± 46.48 (Max: 150) | 37.77 ± 25.53 (Max: 72) | -52.75% |
| -- Pod 3 Mean Queue (Max) | 7.26 ± 13.76 (Max: 38) | 70.57 ± 39.67 (Max: 129) | +872.64% |
| -- **Average Queue Imbalance** | **73.41** | **49.68** | **-32.32%** |
| **Run 2** | | | |
| -- Pod 1 Mean Queue (Max) | 8.68 ± 15.45 (Max: 42) | 59.86 ± 38.97 (Max: 117) | +589.92% |
| -- Pod 2 Mean Queue (Max) | 78.89 ± 45.92 (Max: 148) | 40.83 ± 19.58 (Max: 65) | -48.24% |
| -- Pod 3 Mean Queue (Max) | 45.58 ± 39.99 (Max: 110) | 51.82 ± 41.78 (Max: 118) | +13.69% |
| -- **Average Queue Imbalance** | **70.93** | **40.36** | **-43.10%** |
| **Run 3** | | | |
| -- Pod 1 Mean Queue (Max) | 7.00 ± 13.20 (Max: 36) | 65.31 ± 39.25 (Max: 123) | +832.92% |
| -- Pod 2 Mean Queue (Max) | 74.38 ± 44.10 (Max: 140) | 54.73 ± 38.78 (Max: 113) | -26.42% |
| -- Pod 3 Mean Queue (Max) | 59.17 ± 42.59 (Max: 124) | 39.85 ± 19.55 (Max: 64) | -32.66% |
| -- **Average Queue Imbalance** | **68.28** | **48.18** | **-29.44%** |

Table 5.3 details the queue distribution across **Pod 1**, **Pod 2**, and **Pod 3** across all runs. 

Under HTTP polling, queue distribution was severely asymmetrical: in every run, one pod remained nearly idle (mean queue depth ~7.00 to 8.68) while another pod was heavily overloaded (mean queue depth ~74.38 to 79.93, peaking at a queue depth of 150). 

Under ZMQ streaming, mean queue depths across all three pods converged to a balanced range of ~44.4 to 56.4. The peak queue depth on the bottleneck pod dropped from 150 to 129, and the average queue imbalance across the cluster fell from 70.87 to 46.07—a **35.0% reduction in load imbalance**.

---

## 5.6 Idle CPU Usage and Endpoint Scalability

A critical drawback of pull-based HTTP polling is its persistent resource overhead during zero-traffic idle periods. Under the HTTP polling model, the EPP router continuously executes outbound HTTP status checks while vLLM HTTP server threads continuously handle, parse, and respond to incoming `/metrics` requests—even when no user inference requests are being processed.

As a result, router CPU consumption under HTTP polling scales directly as a linear function of the total number of managed model serving endpoints ($N$). This linear CPU scaling inefficiency is independently documented in the [EPP Operations Guide](https://github.com/llm-d/llm-d-router/blob/main/docs/operations.md), which notes that managing 100 model servers under HTTP polling demands approximately **7.5 CPU cores** (~75 mcores per endpoint) of idle router capacity purely to sustain status check polling loops.

To quantify idle telemetry overhead, we measured mean CPU consumption across the EPP router and vLLM serving pods over a 5-minute window of complete idle serving (0 incoming requests).

![Idle CPU Comparison](idle_cpu_comparison.png)

*Figure 5.4: Comparison of EPP router and vLLM engine idle CPU consumption (mcores) over a 5-minute zero-traffic window.*

As shown in Figure 5.4, in our 3-pod environment, HTTP polling consumes **326.15 mcores** on the EPP router (**108.71 mcores per endpoint**) and **91.48 mcores per pod** on vLLM engines while idling. 

In contrast, ZMQ streaming operates in a completely event-driven manner. When no GPU iterations are executing, vLLM's `ZmqStatLogger` thread remains dormant and emits zero network packets, eliminating unnecessary socket I/O and HTTP request handling. Under ZMQ streaming, total EPP router idle CPU drops to **13.18 mcores** (**4.39 mcores per endpoint**)—a **95.96% reduction** (24.7x efficiency gain). Simultaneously, vLLM idle CPU per pod falls to **17.36 mcores**—an **81.02% reduction** (5.27x efficiency gain).

By eliminating continuous polling checks, ZMQ streaming ensures that router and engine CPU overhead scales dynamically with actual inference workload rather than statically with endpoint count.

---

## 5.7 Section Summary

The empirical evaluation demonstrates that telemetry transport protocol design directly impacts cluster load distribution and tail request latency:

1.  **Elimination of Telemetry Waste**: Fixed-interval HTTP polling generates over 95% redundant duplicate updates during long GPU step executions. ZMQ streaming pushes state snapshots strictly on iteration boundaries, ensuring 80% to 85% of all received updates reflect genuine state changes.
2.  **Mitigation of Chunked Herding**: By emitting updates instantly upon step completion, ZMQ delivers queue state to the router 48 ms faster than 50 ms polling ticks during high-rate bursts. This enables EPP to detect pod saturation sooner, cutting herding blocks shorter and reducing cluster queue imbalance by 35.0%.
3.  **Tail Latency and Throughput Gains**: Preventing extreme queue accumulation on individual pods reduces pre-execution queue wait times, improving P99 TTFT by **16.20%**, P99 End-to-End Latency by **15.18%**, and overall token throughput by **18.44%**.
4.  **Router Resource Efficiency**: Streaming binary `msgpack` frames over persistent TCP connections reduces EPP router CPU overhead by **64.51%** and lowers EPP decision latency P90 by **11.58%**.
5.  **Drastic Idle CPU Reduction**: Eliminates constant polling overhead during zero-traffic idle periods, reducing idle EPP router CPU by **95.96%** (from 108.71 mcores/endpoint down to 4.39 mcores/endpoint) and idle vLLM CPU per pod by **81.02%** (from 91.48 mcores down to 17.36 mcores).

---

# Section 6: Conclusion

This paper presented the design, implementation, and empirical evaluation of ZeroMQ (ZMQ) metrics streaming for real-time LLM inference routing in the Endpoint Picker (EPP) router. 

Traditional HTTP polling architectures suffer from a fundamental mismatch between fixed-time polling tickers and event-driven GPU step execution. Under high-throughput burst workloads, HTTP polling generates massive telemetry overhead—where over 95% of all status checks return redundant duplicate state—while failing to supply timely state updates during rapid traffic bursts. Tightening the polling ticker paradoxically exacerbates latency by triggering severe bufferbloat and telemetry stalls.

To address these limitations, we engineered an asynchronous push-based streaming architecture using ZeroMQ. By transmitting binary `msgpack` metric snapshots over long-lived TCP sockets directly upon vLLM scheduling step completion, ZMQ synchronizes telemetry transmission with actual engine execution. Incorporating publisher-side queue coalescing guarantees that intermediate historical frames are silently dropped, ensuring the router always receives the latest operational snapshot without stream queue backlogs.

Empirical evaluation across a multi-pod cluster running `Qwen3-32B` under a 300 QPS burst workload demonstrated substantial performance and efficiency gains over the HTTP polling baseline:
*   **Reduced Tail Latency**: Time to First Token (TTFT) P99 improved by **16.20%** (from 54.92s to 46.02s) and End-to-End P99 latency improved by **15.18%**.
*   **Increased System Throughput**: Overall cluster token throughput rose by **18.44%** (from 31,177 to 36,925 tokens/s).
*   **Improved Cluster Load Balancing**: Delivering queue state updates 48 ms faster during burst arrival cut initial routing herds shorter, reducing cluster queue depth imbalance by **35.0%**.
*   **Lower Router Overhead**: Streaming binary msgpack frames over persistent sockets reduced active EPP router CPU consumption by **64.51%** and lowered P90 scheduling decision latency by **11.58%**.
*   **Drastic Idle CPU Reduction**: Reduced idle EPP router CPU overhead by **95.96%** (from 108.71 to 4.39 mcores per endpoint) and idle vLLM CPU per pod by **81.02%** (from 91.48 to 17.36 mcores), eliminating constant polling work during zero-traffic periods.

Our technical comparison also demonstrated that ZMQ outperforms gRPC streaming for telemetry collection by avoiding HTTP/2 flow-control backpressure and achieving lower inter-arrival update delays across high message frequencies.

In conclusion, transitioning from pull-based polling to event-driven, coalesced push streaming eliminates telemetry transport bottlenecks, prevents runaway herding, and maximizes resource utilization in high-performance LLM inference infrastructure.

