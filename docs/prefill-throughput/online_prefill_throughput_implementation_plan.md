# Technical Implementation Plan: Online Prefill Throughput Estimation (Simplified Direct Metrics)

## 1. Executive Summary & Component Overview

This implementation plan details the technical execution for replacing static `PeakPrefillThroughput` configuration in `llm-d-router` with real-time, online-measured prefill throughput derived from vLLM step-level ZMQ telemetry.

Based on architectural simplification (Option 1), throughput is stored directly on `Metrics` via `ep.UpdateMetrics(clone)` and read directly by `prefixcacheaffinity` via `ep.GetMetrics().ComputePrefillThroughput`. This eliminates the need for separate attribute key packages, `ep.Put()` map calls, or dynamic attribute key lookups.

The implementation spans 4 target files:
1. `pkg/epp/framework/plugins/datalayer/source/zmqmetrics/types.go` (Msgpack schema)
2. `pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics/extractor.go` & `tracker.go` (Ingestion, fallback decoding, and rolling buffer tracking)
3. `pkg/epp/framework/interface/datalayer/metrics.go` (Metrics snapshot data model & `Clone()` contract)
4. `pkg/epp/framework/plugins/scheduling/filter/prefixcacheaffinity/plugin.go` (Scheduling filter consumption & fallback)

---

## 2. System Architecture & Component Interaction

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           vLLM Model Server                             │
│  Emits step-level ZMQ msgpack payload:                                  │
│  { "num_requests_running": 2, "kv_cache_usage_perc": 0.45,             │
│    "num_prefill_computed_tokens": 1024, "num_prefill_cached_tokens": 4096,│
│    "num_prefill_total_tokens": 5120, "batch_execution_latency_ms": 45.2}│
└────────────────────────────────────┬────────────────────────────────────┘
                                     │
                                     ▼  ZMQ Stream (tcp://<Endpoint_IP>:<Port>)
┌─────────────────────────────────────────────────────────────────────────┐
│                      ZMQMetricsExtractor                                │
│  pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics              │
│                                                                         │
│  1. Unmarshals ZmqMetricsStats (with msgpack tags & map fallbacks)      │
│  2. Filters out pure decode steps (NumPrefillComputedTokens == 0)       │
│  3. Rate := ext.tracker.AddReading(epKey, computed, latency_ms)         │
│  4. clone := ep.GetMetrics().Clone(); clone.ComputePrefillThroughput=rate│
│  5. ep.UpdateMetrics(clone)                                             │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │
                                     ▼  Atomic Snapshot Update via ep.UpdateMetrics()
┌─────────────────────────────────────────────────────────────────────────┐
│                           Endpoint.Metrics                              │
│  pkg/epp/framework/interface/datalayer/metrics.go                      │
│                                                                         │
│  • Pure Snapshot Struct holding ComputePrefillThroughput (float64)      │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │
                                     ▼  Direct Access via ep.GetMetrics()
┌─────────────────────────────────────────────────────────────────────────┐
│                    PrefixCacheAffinity Filter                           │
│  pkg/epp/framework/plugins/scheduling/filter/prefixcacheaffinity      │
│                                                                         │
│  1. Reads metrics := ep.GetMetrics()                                    │
│  2. If metrics.ComputePrefillThroughput > 0, use online throughput      │
│  3. Fallback: Uses config.PeakPrefillThroughput if online metric is 0   │
│  4. TTFT = (inFlightTokens / throughput) * 1000                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Concrete Code Specifications by Target File

### 3.1 ZMQ Protocol Schema (`pkg/epp/framework/plugins/datalayer/source/zmqmetrics/types.go`)

Update `ZmqMetricsStats` struct to include explicit msgpack tags for step-level prefill telemetry:

```go
type ZmqMetricsStats struct {
	NumRequestsRunning       int            `msgpack:"num_requests_running"`
	NumRequestsWaiting       int            `msgpack:"num_requests_waiting"`
	KVCacheUsagePerc         float64        `msgpack:"kv_cache_usage_perc"`
	CacheConfigInfo          map[string]any `msgpack:"cache_config_info"`
	EngineID                 string         `msgpack:"engine_id"`
	NumPrefillComputedTokens int            `msgpack:"num_prefill_computed_tokens"`
	NumPrefillCachedTokens   int            `msgpack:"num_prefill_cached_tokens"`
	NumPrefillTotalTokens    int            `msgpack:"num_prefill_total_tokens"`
	BatchExecutionLatencyMs  float64        `msgpack:"batch_execution_latency_ms"`
}
```

---

### 3.2 Extractor, Config & Fallback Parsers (`pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics/extractor.go`)

#### 1. Configuration & Factory Specification
```go
type Config struct {
	PrefillBufferCapacity int `json:"prefillBufferCapacity,omitempty"`
}

var DefaultConfig = Config{
	PrefillBufferCapacity: 5,
}

type Extractor struct {
	typedName fwkplugin.TypedName
	config    Config
	tracker   *prefillTracker
}

func NewZMQMetricsExtractor(name string, config Config) *Extractor {
	if name == "" {
		name = ZMQExtractorType
	}
	if config.PrefillBufferCapacity <= 0 {
		config.PrefillBufferCapacity = DefaultConfig.PrefillBufferCapacity
	}
	return &Extractor{
		typedName: fwkplugin.TypedName{Type: ZMQExtractorType, Name: name},
		config:    config,
		tracker:   newPrefillTracker(config.PrefillBufferCapacity),
	}
}

func Factory(name string, rawParameters *json.Decoder, _ fwkplugin.Handle) (fwkplugin.Plugin, error) {
	config := DefaultConfig
	if rawParameters != nil {
		if err := rawParameters.Decode(&config); err != nil {
			return nil, fmt.Errorf("failed to unmarshal config: %w", err)
		}
	}
	return NewZMQMetricsExtractor(name, config), nil
}
```

#### 2. Extractor Execution (`Extract`)
```go
func (ext *Extractor) Extract(ctx context.Context, in fwkdl.StreamInput[[]byte]) error {
	payload := in.Payload
	var stats sourcezmq.ZmqMetricsStats

	if err := decodeMsgpackPayload(payload, &stats); err != nil {
		return fmt.Errorf("failed to unmarshal msgpack: %w", err)
	}

	ep := in.Endpoint
	epKey := ep.GetMetadata().NamespacedName.String()
	current := ep.GetMetrics()
	clone := current.Clone()

	clone.RunningRequestsSize = stats.NumRequestsRunning
	clone.WaitingQueueSize = stats.NumRequestsWaiting
	clone.KVCacheUsagePercent = stats.KVCacheUsagePerc
	clone.NumPrefillComputedTokens = stats.NumPrefillComputedTokens
	clone.NumPrefillCachedTokens = stats.NumPrefillCachedTokens
	clone.NumPrefillTotalTokens = stats.NumPrefillTotalTokens
	clone.BatchExecutionLatencyMs = stats.BatchExecutionLatencyMs

	// Process prefill telemetry if prefill work occurred
	if stats.NumPrefillComputedTokens > 0 {
		rate := ext.tracker.AddReading(epKey, stats.NumPrefillComputedTokens, stats.BatchExecutionLatencyMs)
		clone.ComputePrefillThroughput = rate
	}

	clone.UpdateTime = time.Now()
	ep.UpdateMetrics(clone)
	return nil
}
```

#### 3. Fallback Map Parser
```go
func populateStatsFromMap(m map[string]any, target *sourcezmq.ZmqMetricsStats) {
	... // existing fields
	if val, ok := parseToInt(m["num_prefill_computed_tokens"]); ok {
		target.NumPrefillComputedTokens = val
	}
	if val, ok := parseToInt(m["num_prefill_cached_tokens"]); ok {
		target.NumPrefillCachedTokens = val
	}
	if val, ok := parseToInt(m["num_prefill_total_tokens"]); ok {
		target.NumPrefillTotalTokens = val
	}
	if val, ok := parseToFloat(m["batch_execution_latency_ms"]); ok {
		target.BatchExecutionLatencyMs = val
	}
}
```

---

### 3.3 Rolling Buffer Tracker (`pkg/epp/framework/plugins/datalayer/extractor/zmqmetrics/tracker.go`)

Create `tracker.go` co-located in the `zmqmetrics` package:

```go
package zmqmetrics

import (
	"math"
	"sync"
)

type prefillSample struct {
	computedTokens          int
	batchExecutionLatencyMs float64
}

type ringBuffer struct {
	samples []prefillSample
	idx     int
	count   int
}

type prefillTracker struct {
	mu       sync.RWMutex
	capacity int
	buffers  map[string]*ringBuffer
}

func newPrefillTracker(capacity int) *prefillTracker {
	return &prefillTracker{
		capacity: capacity,
		buffers:  make(map[string]*ringBuffer),
	}
}

func (t *prefillTracker) AddReading(epKey string, computedTokens int, latencyMs float64) float64 {
	if computedTokens <= 0 || latencyMs <= 0 || math.IsNaN(latencyMs) || math.IsInf(latencyMs, 0) {
		t.mu.RLock()
		buf, exists := t.buffers[epKey]
		var currentRate float64
		if exists {
			currentRate = buf.computeRate()
		}
		t.mu.RUnlock()
		return currentRate
	}

	t.mu.Lock()
	defer t.mu.Unlock()

	buf, exists := t.buffers[epKey]
	if !exists {
		buf = &ringBuffer{
			samples: make([]prefillSample, t.capacity),
		}
		t.buffers[epKey] = buf
	}

	buf.samples[buf.idx] = prefillSample{
		computedTokens:          computedTokens,
		batchExecutionLatencyMs: latencyMs,
	}
	buf.idx = (buf.idx + 1) % t.capacity
	if buf.count < t.capacity {
		buf.count++
	}

	return buf.computeRate()
}

func (b *ringBuffer) computeRate() float64 {
	if b.count == 0 {
		return 0
	}
	var totalTokens int
	var totalLatencyMs float64

	for i := 0; i < b.count; i++ {
		totalTokens += b.samples[i].computedTokens
		totalLatencyMs += b.samples[i].batchExecutionLatencyMs
	}

	if totalLatencyMs <= 0 || math.IsNaN(totalLatencyMs) || math.IsInf(totalLatencyMs, 0) {
		return 0
	}

	rate := float64(totalTokens) / (totalLatencyMs / 1000.0)
	if math.IsNaN(rate) || math.IsInf(rate, 0) {
		return 0
	}
	return rate
}

func (t *prefillTracker) RemoveEndpoint(epKey string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	delete(t.buffers, epKey)
}
```

---

### 3.4 DataLayer Metrics Snapshot & `Clone()` (`pkg/epp/framework/interface/datalayer/metrics.go`)

Update `Metrics` struct and `Clone()` method:

```go
type Metrics struct {
	ActiveModels            map[string]int
	WaitingModels           map[string]int
	MaxActiveModels         int
	RunningRequestsSize     int
	WaitingQueueSize        int
	KVCacheUsagePercent     float64
	KvCacheMaxTokenCapacity int
	CacheBlockSize          int
	CacheNumBlocks          int

	// New raw scalar telemetry fields
	NumPrefillComputedTokens int
	NumPrefillCachedTokens   int
	NumPrefillTotalTokens    int
	BatchExecutionLatencyMs  float64

	// Derived online prefill throughput (tokens/sec)
	ComputePrefillThroughput float64

	UpdateTime time.Time
}

func (m *Metrics) Clone() *Metrics {
	if m == nil {
		return nil
	}
	activeModels := make(map[string]int, len(m.ActiveModels))
	maps.Copy(activeModels, m.ActiveModels)
	waitingModels := make(map[string]int, len(m.WaitingModels))
	maps.Copy(waitingModels, m.WaitingModels)
	return &Metrics{
		ActiveModels:            activeModels,
		WaitingModels:           waitingModels,
		MaxActiveModels:         m.MaxActiveModels,
		RunningRequestsSize:     m.RunningRequestsSize,
		WaitingQueueSize:        m.WaitingQueueSize,
		KVCacheUsagePercent:     m.KVCacheUsagePercent,
		KvCacheMaxTokenCapacity: m.KvCacheMaxTokenCapacity,
		CacheBlockSize:          m.CacheBlockSize,
		CacheNumBlocks:          m.CacheNumBlocks,
		NumPrefillComputedTokens: m.NumPrefillComputedTokens,
		NumPrefillCachedTokens:   m.NumPrefillCachedTokens,
		NumPrefillTotalTokens:    m.NumPrefillTotalTokens,
		BatchExecutionLatencyMs:  m.BatchExecutionLatencyMs,
		ComputePrefillThroughput: m.ComputePrefillThroughput,
		UpdateTime:              m.UpdateTime,
	}
}
```

---

### 3.5 Scheduling Filter Access (`pkg/epp/framework/plugins/scheduling/filter/prefixcacheaffinity/plugin.go`)

Update `endpointTTFT()` to read `ComputePrefillThroughput` directly from `ep.GetMetrics()`:

```go
func (p *Plugin) endpointTTFT(ep fwksched.Endpoint) float64 {
	if p.config.usesLatencyPredictor() {
		if raw, ok := ep.Get(p.latencyPredictionInfoDataKey.String()); ok {
			info := raw.(*attrlatency.LatencyPredictionInfo)
			return info.TTFT()
		}
		return math.MaxFloat64
	}

	throughput := p.config.PeakPrefillThroughput
	if m := ep.GetMetrics(); m != nil && m.ComputePrefillThroughput > 0 {
		throughput = m.ComputePrefillThroughput
	}

	return float64(p.inFlightTokens(ep)) / throughput * 1000
}
```

---

## 4. Verification & Testing Strategy

1. **Unit Tests**:
   - `types_test.go`: Test unmarshaling of `num_prefill_computed_tokens`, `num_prefill_cached_tokens`, `num_prefill_total_tokens`, `batch_execution_latency_ms`.
   - `extractor_test.go`: Test struct and map unmarshaling for prefill fields and metric updates via `ep.UpdateMetrics()`.
   - `tracker_test.go`: Test decode step filtering (`NumPrefillComputedTokens == 0`), ratio math ($\sum \text{tokens} / \sum \text{latency}$), zero/negative latency guards, `NaN`/`Inf` protection, and `RemoveEndpoint()` memory cleanup.
   - `metrics_test.go`: Test `Metrics.Clone()` field copying for all new scalar fields.
   - `plugin_test.go`: Test TTFT evaluation with dynamic throughput via `ep.GetMetrics().ComputePrefillThroughput` vs. mandatory static fallback when metric is 0.
2. **Presubmit Gate**:
   - Run `make presubmit` to confirm zero lint, format, or test failures.
