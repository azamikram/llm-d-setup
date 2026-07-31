# Bimodal Data Generator Implementation Guide

This document details how to independently implement the **Bimodal Data Generator** feature on the `main` branch, along with testing and verification procedures.

---

## 1. Feature Overview

The Bimodal Data Generator (`--data.type bimodal`) allows `inference-perf` to produce synthetic benchmark traffic matching two distinct request modes (**Mode A** and **Mode B**) within the same benchmark run. 

### Key Capabilities
- **Dual Workload Profiles**: Configurable system prompt length, user prompt distribution, output token length distribution, and group count for each mode.
- **Deterministic Ratio Sampling**: `mode_a_ratio` controls the proportion of Mode A vs. Mode B requests using seed-based hash hashing for exact reproducibility across workers.

---

## 2. Files to Modify & Create

| Action | Path | Description |
| :--- | :--- | :--- |
| **Create** | `inference_perf/config/datagen/bimodal.py` | Defines `BimodalConfig` Pydantic model. |
| **Modify** | `inference_perf/config/datagen/config.py` | Adds `Bimodal` to `DataGenType` enum and `bimodal` field to `DataConfig`. |
| **Modify** | `inference_perf/config/datagen/__init__.py` | Exports `BimodalConfig`. |
| **Modify** | `inference_perf/config/__init__.py` | Exports `BimodalConfig`. |
| **Create** | `inference_perf/datagen/bimodal_datagen.py` | Implements `BimodalDataGenerator`. |
| **Modify** | `inference_perf/datagen/__init__.py` | Exports `BimodalDataGenerator`. |
| **Modify** | `inference_perf/main.py` | Registers `BimodalDataGenerator` in the factory mapping. |
| **Modify** | `docs/cli_flags.md` | Documents CLI flags for `--data.bimodal.*`. |
| **Create** | `tests/test_bimodal_datagen.py` | Comprehensive unit test suite. |

---

## 3. Step-by-Step Code Changes

### Step 3.1: Create `inference_perf/config/datagen/bimodal.py`

Create `inference_perf/config/datagen/bimodal.py` with the configuration schema:

```python
from typing import Optional, Union
from pydantic import BaseModel, Field
from inference_perf.config.common import Distribution


class BimodalConfig(BaseModel):
    """Configuration for bimodal data generator."""

    mode_a_system_prompt_len: int = Field(
        0, ge=0, description="Length of shared system prompt prefix (KV cache) for Mode A requests"
    )
    mode_a_groups: int = Field(1, ge=1, description="Number of KV cache groups for Mode A requests")
    mode_a_user_prompt_len: Union[int, Distribution] = Field(
        10, description="Length or distribution of Mode A user prompt in tokens"
    )
    mode_a_output_len: Union[int, Distribution] = Field(
        10, description="Length or distribution of Mode A output generation in tokens"
    )

    mode_b_system_prompt_len: int = Field(
        0, ge=0, description="Length of shared system prompt prefix (KV cache) for Mode B requests"
    )
    mode_b_groups: int = Field(1, ge=1, description="Number of KV cache groups for Mode B requests")
    mode_b_user_prompt_len: Union[int, Distribution] = Field(
        1024, description="Length or distribution of Mode B user prompt in tokens"
    )
    mode_b_output_len: Union[int, Distribution] = Field(
        1024, description="Length or distribution of Mode B output generation in tokens"
    )

    mode_a_ratio: float = Field(0.5, ge=0.0, le=1.0, description="Proportion of Mode A requests (0.0 to 1.0)")
    seed: Optional[int] = Field(None, description="Random seed for reproducibility")
```

### Step 3.2: Update `inference_perf/config/datagen/config.py`

1. Add `Bimodal = "bimodal"` to `DataGenType` enum.
2. Add `bimodal: Optional[BimodalConfig] = None` field to `DataConfig`.

```python
from inference_perf.config.datagen.bimodal import BimodalConfig

class DataGenType(Enum):
    # ... existing types ...
    Bimodal = "bimodal"

class DataConfig(StrictBaseModel):
    # ... existing configs ...
    bimodal: Optional[BimodalConfig] = None
```

### Step 3.3: Implement `inference_perf/datagen/bimodal_datagen.py`

Create `inference_perf/datagen/bimodal_datagen.py` extending `DataGenerator`:

```python
import hashlib
import logging
from typing import Generator, List, Optional
import numpy as np

from inference_perf.apis.base import APIType, CompletionAPIData, InferenceAPIData, LazyLoadInferenceAPIData
from inference_perf.config.apis.config import APIConfig
from inference_perf.config.datagen.bimodal import BimodalConfig
from inference_perf.config.datagen.config import DataConfig
from inference_perf.datagen.base import DataGenerator
from inference_perf.datagen.shared_prefix_datagen import generate_random_exact_length_text
from inference_perf.tokenizer.base import Tokenizer
from inference_perf.utils.numeric.distribution import resolve_distribution, sample_from_distribution

logger = logging.getLogger(__name__)


class BimodalDataGenerator(DataGenerator):
    """Generator for bimodal prompt workloads."""

    def __init__(self, api_config: APIConfig, data_config: DataConfig, tokenizer: Optional[Tokenizer] = None):
        super().__init__(api_config, data_config, tokenizer)
        if self.data_config.bimodal is None:
            raise ValueError("BimodalConfig must be specified for BimodalDataGenerator")

        self.bimodal_config: BimodalConfig = self.data_config.bimodal
        self.seed = self.bimodal_config.seed if self.bimodal_config.seed is not None else 42
        self.rng = np.random.default_rng(self.seed)

        if self.tokenizer is None:
            raise ValueError("Tokenizer is required for BimodalDataGenerator.")

        self.valid_token_ids = self.tokenizer.get_valid_token_ids()

        self.mode_a_user_prompt_dist = resolve_distribution(self.bimodal_config.mode_a_user_prompt_len)
        self.mode_a_output_dist = resolve_distribution(self.bimodal_config.mode_a_output_len)
        self.mode_b_user_prompt_dist = resolve_distribution(self.bimodal_config.mode_b_user_prompt_len)
        self.mode_b_output_dist = resolve_distribution(self.bimodal_config.mode_b_output_len)

        self.mode_a_system_prompts: List[str] = []
        self.mode_b_system_prompts: List[str] = []

        self._pregenerate_system_prompts()

    def _pregenerate_system_prompts(self) -> None:
        L_A = self.bimodal_config.mode_a_system_prompt_len
        L_B = self.bimodal_config.mode_b_system_prompt_len
        G_A = self.bimodal_config.mode_a_groups
        G_B = self.bimodal_config.mode_b_groups

        if L_A > 0:
            for i in range(G_A):
                self.mode_a_system_prompts.append(
                    self._generate_exact_length_text(L_A, self.seed + 100_000 + i)
                )
        if L_B > 0:
            for i in range(G_B):
                self.mode_b_system_prompts.append(
                    self._generate_exact_length_text(L_B, self.seed + 200_000 + i)
                )

    def _is_mode_a(self, index: int) -> bool:
        hash_input = f"{self.seed}-{index}".encode("utf-8")
        hash_val = int(hashlib.md5(hash_input).hexdigest()[:8], 16)
        return (hash_val / (0xFFFFFFFF + 1)) < self.bimodal_config.mode_a_ratio

    def _get_group_id(self, index: int, num_groups: int, salt: str) -> int:
        if num_groups <= 1:
            return 0
        hash_input = f"{self.seed}-{salt}-{index}".encode("utf-8")
        return int(hashlib.md5(hash_input).hexdigest()[:8], 16) % num_groups

    def _generate_exact_length_text(self, target_len: int, request_seed: int) -> str:
        request_rng = np.random.default_rng(request_seed)
        text, _ = generate_random_exact_length_text(
            request_rng, self.valid_token_ids, self.tokenizer, target_len
        )
        return text

    def load_lazy_data(self, data: LazyLoadInferenceAPIData) -> InferenceAPIData:
        n = data.data_index
        sampling_seed = self.seed + n
        text_seed = self.seed + 500_000 + n
        sampling_rng = np.random.default_rng(sampling_seed)

        if self._is_mode_a(n):
            user_prompt_len = int(sample_from_distribution(self.mode_a_user_prompt_dist, 1, rng=sampling_rng)[0])
            output_len = int(sample_from_distribution(self.mode_a_output_dist, 1, rng=sampling_rng)[0])
            if self.bimodal_config.mode_a_system_prompt_len > 0:
                group_id = self._get_group_id(n, self.bimodal_config.mode_a_groups, "mode_a")
                text = self.mode_a_system_prompts[group_id] + " " + self._generate_exact_length_text(user_prompt_len, text_seed)
            else:
                text = self._generate_exact_length_text(user_prompt_len, text_seed)
        else:
            user_prompt_len = int(sample_from_distribution(self.mode_b_user_prompt_dist, 1, rng=sampling_rng)[0])
            output_len = int(sample_from_distribution(self.mode_b_output_dist, 1, rng=sampling_rng)[0])
            if self.bimodal_config.mode_b_system_prompt_len > 0:
                group_id = self._get_group_id(n, self.bimodal_config.mode_b_groups, "mode_b")
                text = self.mode_b_system_prompts[group_id] + " " + self._generate_exact_length_text(user_prompt_len, text_seed)
            else:
                text = self._generate_exact_length_text(user_prompt_len, text_seed)

        return CompletionAPIData(prompt=text, max_tokens=output_len)

    def get_data(self) -> Generator[InferenceAPIData, None, None]:
        i = 0
        while True:
            yield LazyLoadInferenceAPIData(data_index=i)
            i += 1
```

### Step 3.4: Register Generator in `inference_perf/main.py`

In the data generator instantiation section of `main.py`, map `DataGenType.Bimodal`:

```python
from inference_perf.datagen.bimodal_datagen import BimodalDataGenerator

# Add mapping
if config.data.type == DataGenType.Bimodal:
    data_generator = BimodalDataGenerator(config.api, config.data, tokenizer)
```

---

## 4. Testing & Verification Instructions

### 4.1 Unit Testing

Run pytest on the dedicated test suite:

```bash
pytest tests/test_bimodal_datagen.py -v
```

**Key Unit Assertions to Include**:
1. Ratio verification: `test_bimodal_ratio_distribution` checks that ~50% of 1,000 generated samples match Mode A.
2. Group KV cache prefix verification: `test_bimodal_group_assignment` verifies that prompts in group `i` match `mode_a_system_prompts[i]`.
3. Distribution sampling: `test_user_prompt_distribution_sampling` validates normal/poisson/uniform sampling behavior.

### 4.2 End-to-End CLI Verification

Execute `inference-perf` with mock server or local vLLM instance:

```bash
python -m inference_perf.main \
  --data.type=bimodal \
  --data.bimodal.mode_a_ratio=0.7 \
  --data.bimodal.mode_a_system_prompt_len=128 \
  --data.bimodal.mode_a_groups=2 \
  --data.bimodal.mode_a_user_prompt_len=32 \
  --data.bimodal.mode_a_output_len=16 \
  --data.bimodal.mode_b_system_prompt_len=512 \
  --data.bimodal.mode_b_groups=4 \
  --data.bimodal.mode_b_user_prompt_len=256 \
  --data.bimodal.mode_b_output_len=128 \
  --load.type=constant \
  --load.interval=0.1
```

Verify that requests are produced without errors and token distributions follow the specified ratio.
