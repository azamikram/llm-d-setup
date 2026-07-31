# Metrics-Only Mode Implementation Guide

This document details how to implement **Metrics-Only Mode** (`--report.request_lifecycle.metrics_only`) on `main`, along with testing and verification procedures.

---

## 1. Feature Overview

During high-throughput benchmarks (thousands of requests/sec or tens of thousands of output tokens/sec), accumulating raw request payload strings (`request_data`), response body text (`response_data`), SSE chunk text payloads (`response_chunks`), and growing arrays of chunk timestamps (`chunk_times`) consumes significant CPU and RAM resources on the client and introduces heavy IPC serialization overhead across worker processes.

**Metrics-Only Mode** addresses this by:
1. **Gated Execution**: `metrics_only` mode is active **only if both `metrics_only == True` AND `per_request == True`** in `report_config.request_lifecycle`. If `per_request == False`, `metrics_only` is a no-op and standard benchmark recording applies.
2. **Payload & Text String Omission**: Preventing heap string allocations for raw request payload strings (`request_data`), response body text (`response_data`), and streaming SSE chunk text buffers (`response_chunks`) directly at client parse time.
3. **Timestamp Handling**: Trimming `chunk_times` down from thousands of floats to 2 elements (`[first_chunk_time, last_chunk_time]`) during stream parsing.
4. **Latency Computation & Storage**: Computing `ttft_sec` and `tpot_sec` inside `summarize_requests` for each request regardless of `metrics_only`, and populating `response_metrics.ttft_sec` and `response_metrics.tpot_sec`.
5. **Final Storage Trimming**: If `metrics_only` is active, setting `chunk_times` to `[]` on `StreamedResponseMetrics` objects prior to final JSON report generation.
6. **Schema Backward Compatibility**: Maintaining 100% schema backward compatibility for `per_request_lifecycle_metrics.json` and summary reports without breaking Pydantic models or function signatures.

---

## 2. Files to Modify

| Path | Description |
| :--- | :--- |
| `inference_perf/config/reportgen/config.py` | Adds `metrics_only: bool = False` to `RequestLifecycleMetricsReportConfig`. |
| `inference_perf/config/apis/config.py` | Adds internal `metrics_only: bool = False` attribute to `APIConfig`. |
| `inference_perf/config/config.py` | Synchronizes `config.api.metrics_only` from `config.report.request_lifecycle.metrics_only and config.report.request_lifecycle.per_request` during config validation. |
| `inference_perf/apis/base.py` | Adds `request_size_bytes: int = 0` to `RequestLifecycleMetric`, and `ttft_sec: Optional[float] = None`, `tpot_sec: Optional[float] = None` to `StreamedResponseMetrics`. |
| `inference_perf/apis/streaming_parser.py` | Updates `parse_sse_stream` with optional `metrics_only: bool = False` parameter to avoid accumulating string chunks and raw content buffers, trimming `chunk_times` to `[first_chunk_time, last_chunk_time]`. |
| `inference_perf/apis/chat.py` | Passes `config.metrics_only` into `parse_sse_stream`. |
| `inference_perf/apis/completion.py` | Passes `config.metrics_only` into `parse_sse_stream`. |
| `inference_perf/apis/anthropic_messages.py` | Passes `config.metrics_only` into `parse_sse_stream`. |
| `inference_perf/main.py` | Ensures CLI overrides enforce `config.api.metrics_only = config.report.request_lifecycle.metrics_only and config.report.request_lifecycle.per_request`. |
| `inference_perf/client/modelserver/openai_client.py` | Reads `self.client.api_config.metrics_only`, records `request_size_bytes` (including on error paths), and drops `request_data` and `response_data` strings. |
| `inference_perf/reportgen/base.py` | Updates `summarize_requests` to calculate `ttft_sec` and `tpot_sec` on `response_metrics`, and clears `chunk_times = []` when generating `per_request_lifecycle_metrics.json` under `metrics_only=True`. |
| `docs/cli_flags.md` | Documents CLI flag `--report.request_lifecycle.metrics_only`. |

---

## 3. Step-by-Step Code Changes

### Step 3.1: Update Config Schemas

#### `inference_perf/config/reportgen/config.py`
Add `metrics_only` to `RequestLifecycleMetricsReportConfig`:
```python
class RequestLifecycleMetricsReportConfig(StrictBaseModel):
    summary: Optional[bool] = True
    per_stage: Optional[bool] = True
    per_request: Optional[bool] = False
    per_adapter: Optional[bool] = True
    per_adapter_stage: Optional[bool] = False
    percentiles: List[float] = [0.1, 1, 5, 10, 25, 50, 75, 90, 95, 99, 99.9]
    use_server_output_tokens: bool = False
    max_error_messages: int = 100
    metrics_only: bool = False
```

#### `inference_perf/config/apis/config.py`
Add internal `metrics_only: bool = False` attribute to `APIConfig`:

```python
class APIConfig(StrictBaseModel):
    type: APIType = APIType.Completion
    streaming: bool = False
    headers: Optional[dict[str, str]] = None
    slo_unit: Optional[str] = None
    slo_tpot_header: Optional[str] = None
    slo_ttft_header: Optional[str] = None
    response_format: Optional[ResponseFormat] = None
    session_id_header_key: Optional[str] = None
    metrics_only: bool = False
```

---

### Step 3.2: Propagate Config Flag with `per_request` Gate

In `inference_perf/config/config.py`, add synchronization in `model_post_init` / config validation so programmatic instantiation also propagates the setting (enforcing `metrics_only` only when `per_request` is True):

```python
class Config(StrictBaseModel):
    # ... existing fields ...

    def model_post_init(self, __context: Any) -> None:
        super().model_post_init(__context)
        if self.report and self.report.request_lifecycle:
            self.api.metrics_only = (
                self.report.request_lifecycle.metrics_only and self.report.request_lifecycle.per_request
            )
```

In `main_cli()` inside `inference_perf/main.py`:

```python
config = read_config(args.config_file, cli_overrides)
config.api.metrics_only = (
    config.report.request_lifecycle.metrics_only and config.report.request_lifecycle.per_request
)
```

---

### Step 3.3: Update Metric Models (`inference_perf/apis/base.py`)

Add `request_size_bytes` to `RequestLifecycleMetric`, and `ttft_sec` / `tpot_sec` to `StreamedResponseMetrics`:

```python
class StreamedResponseMetrics(ResponseMetrics):
    response_chunks: List[str] = []
    chunk_times: List[float] = []
    output_token_times: List[float] = []
    ttft_sec: Optional[float] = None
    tpot_sec: Optional[float] = None


class RequestLifecycleMetric(BaseModel):
    stage_id: Optional[int] = None
    session_id: Optional[str] = None
    scheduled_time: float
    start_time: float
    end_time: float
    request_data: str
    response_data: Optional[str] = None
    request_size_bytes: int = 0
    info: InferenceInfo
    error: Optional[ErrorResponseInfo]

    ttft_slo_sec: Optional[float] = None
    tpot_slo_sec: Optional[float] = None
```

---

### Step 3.4: Update Streaming SSE Parser (`inference_perf/apis/streaming_parser.py`)

Update `parse_sse_stream` signature with an optional `metrics_only: bool = False` parameter. When `metrics_only=True`, prevent building `response_chunks` string lists and `raw_content` byte buffers during iteration, and store only first/last chunk timestamps in `chunk_times`:

```python
async def parse_sse_stream(
    response: ClientResponse,
    extract_content: Callable[[dict[str, Any]], Optional[str]],
    metrics_only: bool = False,
) -> Tuple[str, List[float], str, List[str], Optional[dict[str, Any]]]:
    output_text = ""
    first_time: Optional[float] = None
    last_time: Optional[float] = None
    buffer = b""
    raw_content = b""
    response_chunks: List[str] = []
    server_usage: Optional[dict[str, Any]] = None

    try:
        async for chunk in response.content.iter_any():
            if not metrics_only:
                raw_content += chunk
            buffer += chunk
            while b"\n\n" in buffer:
                message, buffer = buffer.split(b"\n\n", 1)
                message_time = time.perf_counter()
                done = False
                for line in message.split(sep=b"\n"):
                    if line.startswith(b"data:"):
                        data_str = line.removeprefix(b"data: ").strip()
                        if data_str == b"[DONE]":
                            done = True
                            break
                        try:
                            data = json.loads(data_str)
                            usage = data.get("usage")
                            if not isinstance(usage, dict):
                                message_data = data.get("message")
                                if isinstance(message_data, dict):
                                    usage = message_data.get("usage")
                            if isinstance(usage, dict):
                                server_usage = {**(server_usage or {}), **usage}
                            if content := extract_content(data):
                                output_text += content
                                if first_time is None:
                                    first_time = message_time
                                last_time = message_time
                                if not metrics_only:
                                    response_chunks.append(data_str.decode("utf-8", errors="ignore"))
                        except (json.JSONDecodeError, IndexError):
                            continue
                if done:
                    break
    except Exception as e:
        raise StreamInterruptedError(e, raw_content.decode("utf-8", errors="ignore")) from e

    chunk_times = (
        [first_time, last_time]
        if (first_time and last_time and first_time != last_time)
        else ([first_time] if first_time else [])
    ) if metrics_only else chunk_times  # standard accum for metrics_only=False

    return (
        output_text,
        chunk_times,
        raw_content.decode("utf-8", errors="ignore") if not metrics_only else "",
        response_chunks,
        server_usage,
    )
```

---

### Step 3.5: Pass `metrics_only` in API Handlers (`chat.py`, `completion.py`, `anthropic_messages.py`)

Pass `config.metrics_only` into `parse_sse_stream` in `process_response()`:

```python
async def process_response(
    self, response: ClientResponse, config: APIConfig, tokenizer: CustomTokenizer, lora_adapter: Optional[str] = None
) -> InferenceInfo:
    if config.streaming:
        output_text, chunk_times, raw_content, response_chunks, server_usage = await parse_sse_stream(
            response,
            extract_content=lambda data: data.get("choices", [{}])[0].get("delta", {}).get("content"),
            metrics_only=config.metrics_only,
        )

        prompt_len = self._count_prompt_tokens(tokenizer)
        output_len = tokenizer.count_tokens(output_text, add_special_tokens=False)

        return InferenceInfo(
            request_metrics=self._build_request_metrics(prompt_len, output_len),
            response_metrics=StreamedResponseMetrics(
                response_chunks=response_chunks,
                chunk_times=chunk_times,
                output_tokens=output_len,
                output_token_times=chunk_times,
                server_usage=server_usage,
            ),
            lora_adapter=lora_adapter,
            extra_info={"raw_response": raw_content},
        )
```

---

### Step 3.6: Update Client Metric Recording (`inference_perf/client/modelserver/openai_client.py`)

Access `metrics_only` via `self.client.api_config.metrics_only`, record request size in bytes before clearing payloads, and drop `request_data` and `response_data` strings:

```python
metrics_only = self.client.api_config.metrics_only
request_bytes = len(request_data.encode("utf-8")) if request_data else 0

metric = RequestLifecycleMetric(
    stage_id=stage_id,
    session_id=data.session_id if isinstance(data.session_id, str) else None,
    request_data="" if metrics_only else request_data,
    response_data="" if metrics_only else response_content,
    request_size_bytes=request_bytes,
    info=info,
    error=error,
    start_time=start,
    end_time=end_time,
    scheduled_time=scheduled_time,
)
```

---

### Step 3.7: Update Report Generator (`inference_perf/reportgen/base.py`)

Update `summarize_requests` to compute `ttft_sec` and `tpot_sec` on `StreamedResponseMetrics`. If already populated, reuse them:

```python
# In pre-calculation loop for all_successful inside summarize_requests:
for m in all_successful:
    request_latency_values.append(m.end_time - m.start_time)
    response_metrics = m.info.response_metrics

    # Streamed Latency Calculation (TTFT, TPOT, ITL)
    if isinstance(response_metrics, StreamedResponseMetrics):
        # 1. Reuse or compute TTFT & TPOT
        if response_metrics.ttft_sec is not None:
            ttft = response_metrics.ttft_sec
            tpot = response_metrics.tpot_sec
        else:
            token_times = response_metrics.output_token_times or response_metrics.chunk_times
            out_tokens = effective_output_tokens(response_metrics, use_server_output_tokens)
            if token_times:
                ttft = token_times[0] - m.start_time
                duration = token_times[-1] - token_times[0]
                tpot = (duration / (out_tokens - 1)) if (out_tokens > 1 and len(token_times) > 1) else None
            else:
                ttft = None
                tpot = None

            # Record computed latencies on response_metrics
            response_metrics.ttft_sec = ttft
            response_metrics.tpot_sec = tpot

        ttft_values.append(ttft)
        tpot_values.append(tpot)
        itl_values.append(tpot)
        if tpot is not None:
            inter_token_latencies.append(tpot)
    else:
        ttft_values.append(None)
        tpot_values.append(None)
        itl_values.append(None)
```

#### Final Output Trimming in `per_request_lifecycle_metrics`

When generating `per_request_lifecycle_metrics.json` and `metrics_only` is active, set `chunk_times` to `[]` for each streamed metric:

```python
if report_config.request_lifecycle.per_request:
    contents = []
    is_metrics_only = report_config.request_lifecycle.metrics_only
    for metric in request_metrics:
        if is_metrics_only and isinstance(metric.info.response_metrics, StreamedResponseMetrics):
            metric.info.response_metrics.chunk_times = []
            metric.info.response_metrics.output_token_times = []
        contents.append(
            {
                "start_time": metric.start_time,
                "end_time": metric.end_time,
                "request": metric.request_data,
                "response": metric.response_data,
                "request_size_bytes": metric.request_size_bytes,
                "info": metric.info.model_dump() if metric.info else None,
                "error": metric.error.model_dump() if metric.error else None,
            }
        )
    report_file = ReportFile(
        name="per_request_lifecycle_metrics",
        contents=contents,
    )
    lifecycle_reports.append(report_file)
```

---

## 4. Testing & Verification Instructions

### 4.1 Unit Testing

Run streaming parser unit tests:

```bash
pytest tests/required/apis/test_streaming_parser.py -v
```

### 4.2 End-to-End Verification & Report Verification

Run benchmark with `--report.request_lifecycle.per_request=True --report.request_lifecycle.metrics_only=True`:

```bash
python -m inference_perf.main \
  --report.request_lifecycle.per_request=True \
  --report.request_lifecycle.metrics_only=True
```

Inspect generated JSON reports:
1. `per_request_lifecycle_metrics.json`: Standard schema structure is preserved, `request_data` and `response_data` are `""`, `response_chunks` is `[]`, `chunk_times` is `[]`, and `info.response_metrics` contains explicit `ttft_sec` and `tpot_sec` alongside token counts.
2. `summary_lifecycle_metrics.json`: `time_to_first_token`, `time_per_output_token`, and `request_size_bytes` percentiles are accurate.
