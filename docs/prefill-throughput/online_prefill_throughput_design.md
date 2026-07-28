# Design Proposal: Online Prefill Throughput Estimation

## 1. Business Need & Problem Statement

### 1.1 Business Need
In LLM inference routing (`llm-d-router`), balancing request load while maximizing KV prefix cache affinity is critical for minimizing Time-to-First-Token (TTFT). The `prefixcacheaffinity` scheduling filter relies on a prefill throughput parameter to estimate endpoint load and determine when sticky prefix affinity should be broken in favor of faster endpoints.

### 1.2 Problem Statement
Currently, `prefixcacheaffinity` uses a static parameter: `PeakPrefillThroughput` (defaulting to 15,928 tokens/sec). 

Static throughput configuration has significant operational limitations:
- **Hardware Heterogeneity**: Clusters host mixed GPU types (e.g. H100 vs. A100 vs. L40S) and Tensor Parallelism degrees with different compute ceilings.
- **Prompt Dynamics**: Processing throughput fluctuates across prompt context lengths and GEMM compute intensities.
- **Operational Complexity**: Requiring users to manually benchmark and configure static throughput numbers per deployment introduces configuration fragility.

---

## 2. Core Objective & Scope

The objective of this design is to **measure the prefill throughput parameter in an online fashion** via model server telemetry, eliminating static configuration.

> **Key Scope Boundary**: We are **not changing the filtering algorithm or behavioral logic** of `prefixcacheaffinity`. We are solely replacing the statically configured throughput parameter with an online-measured dynamic parameter.

### Key Aspects:
- **Step-Level Granularity**: Telemetry is emitted by the model server (vLLM) at **step-level granularity** after each prefill execution step.
- **Computed vs. Cached Token Distinction**: vLLM telemetry explicitly differentiates `num_prefill_computed_tokens` (tokens actually processed through GPU layers) from `num_prefill_cached_tokens` (tokens served instantly from KV cache). This ensures throughput reflects true GPU prefill compute speed rather than cache lookup speed.
- **Direct Metrics Architecture**: Telemetry is updated directly on `Endpoint.Metrics` via `ep.UpdateMetrics(clone)` and read directly via `ep.GetMetrics().ComputePrefillThroughput`, eliminating attribute key mapping overhead.

---

## 3. Design Alternatives & Selection

We evaluated two primary approaches for aggregating step-level telemetry into a stable prefill throughput metric.

### 3.1 Approach A: Count-Based Rolling Buffer ($K$ Readings)
Computes throughput across the latest $K$ prefill step readings (e.g., $K=5$).

$$\text{Throughput} = \frac{\sum_{i=1}^{N} \text{num\_prefill\_computed\_tokens}_i}{\sum_{i=1}^{N} (\text{batch\_execution\_latency\_ms}_i / 1000)} \quad \text{where } N = \min(\text{readings}, K)$$

- **Pros**:
  - Deterministic $O(1)$ memory footprint (fixed array of $K$ samples per endpoint).
  - Handles low or intermittent traffic naturally: retains the last $N$ valid readings as the "last known good" throughput without requiring TTL/expiration logic.
  - Simple implementation with zero timer loops, dynamic slice resizes, or garbage collection overhead.
- **Cons**:
  - Under extremely low request rates, $K$ readings may span a long wall-clock duration.

### 3.2 Approach B: Time-Based Rolling Window ($T$ Seconds)
Accumulates prefill step telemetry received within a sliding wall-clock window of $T$ seconds (e.g., $T=5\text{s}$).

$$\text{Throughput} = \frac{\sum_{t \in T} \text{num\_prefill\_computed\_tokens}_t}{\sum_{t \in T} (\text{batch\_execution\_latency\_ms}_t / 1000)}$$

- **Pros**:
  - Strictly reflects recent pod performance within the explicit time window $T$.
  - Automatically discards old execution readings regardless of sample count.
- **Cons**:
  - Dynamic memory overhead (variable sample count buffer per endpoint).
  - Under sparse traffic (< 1 request per $T$ seconds), the window frequently becomes empty, triggering frequent cold-start fallbacks.

### 3.3 Selected Approach: Count-Based Rolling Buffer ($K$ Readings)
We selected **Approach A (Count-Based Rolling Buffer)** because it is simpler, guarantees a constant $O(1)$ memory footprint per endpoint, and provides a natural mechanism to retain the "last known good" throughput during low-traffic periods without adding expiration timer complexity.

---

## 4. Telemetry Schema & Architecture Integration

### 4.1 Step-Level ZMQ Telemetry (Model Server -> Router)
On the model server side, prefill execution fields are added to `ZmqMetricsStats`:

```python
@dataclass
class ZmqMetricsStats:
    """Snapshot of metrics published over ZMQ."""

    num_requests_running: int = 0
    num_requests_waiting: int = 0
    kv_cache_usage_perc: float = 0.0
    cache_config_info: dict[str, Any] | None = None
    engine_id: str | None = None

    # Step-level prefill execution telemetry
    num_prefill_computed_tokens: int = 0
    num_prefill_cached_tokens: int = 0
    num_prefill_total_tokens: int = 0
    batch_execution_latency_ms: float = 0.0
```

### 4.2 Raw Metrics Extension (`pkg/epp/framework/interface/datalayer/metrics.go`)
Extend `Metrics` on the `Endpoint` struct to store raw scalar telemetry fields and the calculated throughput scalar:

```go
type Metrics struct {
    ...
    // Raw step-level prefill telemetry fields from model server
    NumPrefillComputedTokens int
    NumPrefillCachedTokens   int
    NumPrefillTotalTokens    int
    BatchExecutionLatencyMs  float64

    // Calculated online prefill throughput (tokens/sec)
    ComputePrefillThroughput float64
}
```

### 4.3 Extractor Execution Flow (`ZMQMetricsExtractor` & `prefillTracker`)
Ring buffer tracking is encapsulated inside `prefillTracker` in `pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics`:

1. Extractor decodes `num_prefill_computed_tokens`, `num_prefill_cached_tokens`, `num_prefill_total_tokens`, and `batch_execution_latency_ms`.
2. **Decode Step Filtering**: If `num_prefill_computed_tokens == 0`, the step reading is ignored as a pure decode step.
3. Extractor passes `(num_prefill_computed_tokens, batch_execution_latency_ms)` to its internal `prefillTracker`.
4. `prefillTracker` pushes the sample into the endpoint's $K$-element ring buffer, applies numerical safeguards (protecting against zero/sub-ms latency and `NaN`/`Inf`), and returns the rolling `rate`.
5. Extractor sets `clone.ComputePrefillThroughput = rate`, updates `clone.UpdateTime = time.Now()`, and commits via `ep.UpdateMetrics(clone)`.

---

## 5. Integration with `prefixcacheaffinity` Filter

The filtering logic in `prefixcacheaffinity` remains completely unchanged.

When estimating TTFT from in-flight load:
$$\text{TTFT} = \frac{\text{inFlightTokens}}{\text{PrefillThroughput}} \times 1000$$

Instead of reading `config.PeakPrefillThroughput`, the filter dynamically retrieves `ep.GetMetrics().ComputePrefillThroughput`. If the metric is `0` or missing (unmeasured pod $N=0$), the filter falls back to mandatory `config.PeakPrefillThroughput`.

---

## 6. Configuration Changes

In `pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics`:
- **New Option**: `PrefillBufferCapacity` ($K$, default `5`). Number of step readings retained in the rolling buffer.

In `pkg/epp/framework/plugins/scheduling/filter/prefixcacheaffinity`:
- **Mandatory Fallback**: `PeakPrefillThroughput` (retained as a fallback when ZMQ telemetry is disabled or unmeasured).
