# Sprint 1 — Implementation Guide

## Feasibility và Architecture Validation (Tuần 1–2)

> **Mục tiêu sprint:** Chứng minh Qwen2.5-VL trả lời được FinChart-Bench, và chốt cứng mọi quyết định kiến trúc **trước khi** động vào Terraform. Sprint này không deploy gì lên AWS.
>
> **Nguyên tắc xuyên suốt:** Code viết ở Sprint 1 phải được Sprint 2 **import lại nguyên vẹn**, không viết lại. Notebook chỉ là lớp vỏ gọi vào module `finchart/`. Nếu prompt/parser ở notebook và ở container khác nhau một ký tự, số liệu baseline sẽ vô nghĩa.

---

## 0. Bản đồ artifact

| ID | File | Task | Nghiệm thu |
|---|---|---|---|
| S1-A1 | `notebooks/01_finchart_eda.ipynb` | T2 | Chạy lại từ đầu, sinh `data/profile.json` |
| S1-A2 | `notebooks/02_vlm_baseline.ipynb` | T4 | Sinh câu trả lời thật trên subset |
| S1-A3 | `data/predictions-baseline.jsonl` | T4 | Tính lại metric không cần inference lại |
| S1-A4 | `docs/model-feasibility.md` | T5 | Có quyết định Go/Adjust/No-Go |
| S1-A5 | `docs/architecture-v1.md` | T6 | Rõ Supabase–S3–Lambda–SageMaker–SNS |
| S1-A6 | `docs/adr/001-sagemaker-async.md` | T6 | Nêu trade-off và quyết định |
| S1-A7 | `schemas/inference-contract.json` | T7 | Dùng chung notebook + Lambda + container |

Ngoài ra Sprint 1 sinh ra một artifact **không có trong proposal nhưng bắt buộc phải có**, vì Sprint 2 phụ thuộc hoàn toàn vào nó:

| ID | File | Task | Nghiệm thu |
|---|---|---|---|
| S1-A8 | `finchart/` (Python package) | T3 | `pytest tests/unit` xanh; notebook chỉ gọi module, không định nghĩa logic |

---

## 1. Các quyết định đã chốt sẵn

Không tranh luận lại trong Sprint 1. Sprint 1 chỉ **xác nhận hoặc bác bỏ** chúng.

| Hạng mục | Quyết định | Lý do | Fallback nếu hỏng |
|---|---|---|---|
| Model | `Qwen/Qwen2.5-VL-7B-Instruct` | Apache 2.0, mạnh về chart/document, vLLM hỗ trợ sẵn | → `Qwen2.5-VL-3B-Instruct` |
| Runtime | vLLM (offline `LLM` class trong process) | Không phải dựng OpenAI server; load model một lần | → Transformers handler, kiến trúc cloud giữ nguyên |
| Precision | bfloat16 | A10G hỗ trợ native | → AWQ/INT4 |
| Instance | `ml.g5.2xlarge` (1×A10G 24GB, 8 vCPU, 32GB RAM) | GPU rẻ nhất chứa vừa 7B bf16 | → `ml.g5.4xlarge` (RAM gấp đôi) hoặc model 3B |
| Model artifact | Uncompressed trên S3, nạp qua `model_data_source` | Image nhẹ; model version hóa bằng S3 prefix | → bake vào image |
| Image resolution | `max_pixels = 1280*28*28` | Đòn bẩy chính khi thiếu VRAM | → hạ xuống `768*28*28` |

**Lằn ranh VRAM cần biết trước:** 7B bf16 ≈ 15–16GB weights. A10G có 24GB. Phần còn lại (~7GB) phải chứa vision encoder activations + KV cache. Biểu đồ tài chính độ phân giải cao sinh **rất nhiều** vision token — đây là chỗ dễ OOM nhất, không phải weights. `max_pixels` là van xả áp.

---

## 2. T1 — Môi trường và scaffolding

### 2.1. Kiểm tra GPU

```bash
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
```

**Ngưỡng quyết định:**

| VRAM local | Hành động |
|---|---|
| ≥ 24GB | Chạy baseline local, đúng như kế hoạch |
| 16–23GB | Chạy `Qwen2.5-VL-3B` local để dựng pipeline, rồi chạy 7B trên EC2 `g5.2xlarge` một lần để lấy số thật |
| < 16GB | Dựng pipeline local bằng subset 5 sample + model 3B; chạy baseline thật trên Colab (L4/A100) hoặc EC2 |

> Đừng đốt thời gian ép 7B vào GPU nhỏ. Mục tiêu Sprint 1 là **pipeline đúng**, số liệu có thể lấy trên cloud sau.

### 2.2. Scaffolding

```bash
cd /c/workspace/vlm-fintech

mkdir -p finchart notebooks schemas data docs/adr tests/unit

git init
python -m venv .venv
source .venv/Scripts/activate   # Windows Git Bash; Linux/macOS: source .venv/bin/activate
```

**File: `.gitignore`**

```gitignore
.venv/
__pycache__/
*.pyc
.env
data/images/
data/raw/
data/predictions-*.jsonl
!data/predictions-baseline.jsonl
models/
.ipynb_checkpoints/
*.tfstate
*.tfstate.*
.terraform/
```

**File: `requirements-dev.txt`**

```txt
datasets>=3.0.0
pillow>=10.0.0
pandas>=2.0.0
matplotlib>=3.8.0
jupyterlab>=4.0.0
jupytext>=1.16.0
pytest>=8.0.0
python-dotenv>=1.0.0
huggingface_hub>=0.26.0
```

**File: `requirements-gpu.txt`** — tách riêng vì máy không GPU vẫn cài được `requirements-dev.txt`.

```txt
vllm>=0.7.0
transformers>=4.49.0
qwen-vl-utils>=0.0.8
accelerate>=1.0.0
torch
```

```bash
pip install -r requirements-dev.txt
pip install -r requirements-gpu.txt    # chỉ trên máy có GPU
```

> **Bẫy:** vLLM tự kéo về bản `torch` khớp với nó. Đừng cài `torch` thủ công trước rồi mới cài vLLM — pip sẽ thay bản torch của bạn và có thể lệch CUDA. Luôn để vLLM đi trước trong file requirements.

**Nghiệm thu T1:**

```bash
python -c "import vllm, transformers; print(vllm.__version__, transformers.__version__)"
```

Ghi lại hai version này — chúng sẽ được pin cứng vào Dockerfile ở Sprint 2. Lưu vào `docs/model-feasibility.md` ngay khi có.

---

## 3. T2 — Dataset và EDA (S1-A1)

### 3.1. Tải dataset

FinChart-Bench nằm ở `Tizzzzy/FinChart-Bench` trên HuggingFace.

```bash
huggingface-cli login   # nếu dataset yêu cầu accept license
```

**File: `finchart/types.py`**

```python
"""Kiểu dùng chung, KHÔNG import gì ngoài stdlib.

Tách riêng có chủ ý: Lambda ở Sprint 2 cần QuestionType nhưng KHÔNG được kéo theo
PIL/torch. Mọi thứ trong file này phải chạy được trong Lambda runtime trần.
"""
from __future__ import annotations

from typing import Literal

QuestionType = Literal["true_false", "multiple_choice", "qa"]
JobStatus = Literal["pending", "submitted", "processing", "completed", "failed"]
ParseStatus = Literal["ok", "recovered", "unparseable"]
```

**File: `finchart/dataset.py`**

```python
"""Loading và chuẩn hóa FinChart-Bench về schema nội bộ của dự án."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, asdict

from PIL import Image

from finchart.types import QuestionType

HF_DATASET_ID = "Tizzzzy/FinChart-Bench"


@dataclass(frozen=True)
class Sample:
    """Một đơn vị công việc. Đây là schema nội bộ — mọi thứ downstream chỉ biết đến nó."""

    sample_id: str
    chart_id: str        # nhóm các sample cùng một biểu đồ
    image_sha256: str
    question: str
    question_type: QuestionType
    choices: list[str] | None
    ground_truth: str

    def to_dict(self) -> dict:
        return asdict(self)


def image_sha256(img: Image.Image) -> str:
    """Hash nội dung ảnh đã chuẩn hóa. Ổn định giữa các lần chạy và giữa local/cloud.

    Hash trên PNG bytes đã re-encode chứ không phải file gốc, để cùng một biểu đồ
    lưu ở JPEG và PNG vẫn ra cùng hash.
    """
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return hashlib.sha256(buf.getvalue()).hexdigest()
```

### 3.2. Notebook EDA

Viết notebook ở dạng jupytext `.py` (percent format) để diff được trong git, rồi convert.

**File: `notebooks/01_finchart_eda.py`**

```python
# %% [markdown]
# # 01 — FinChart-Bench EDA
#
# Mục tiêu:
# 1. Khám phá schema thật của dataset (KHÔNG giả định tên cột)
# 2. Phân bố task type / chart / độ phân giải ảnh
# 3. Chốt evaluation subset và ghi ra data/profile.json

# %%
import json
from collections import Counter
from pathlib import Path

from datasets import load_dataset

DATA_DIR = Path("../data")
DATA_DIR.mkdir(exist_ok=True)

# %% [markdown]
# ## Bước 1 — Khám phá schema
#
# Đây là bước quan trọng nhất của cả notebook. Đừng copy tên cột từ bất kỳ đâu,
# kể cả từ guide này. In ra và tự nhìn.

# %%
ds = load_dataset(HF_DATASET_ID)
print("Splits:", {k: len(v) for k, v in ds.items()})

split_name = list(ds.keys())[0]
d = ds[split_name]

print("\n--- FEATURES ---")
for name, feat in d.features.items():
    print(f"{name:24s} {feat}")

print("\n--- SAMPLE 0 ---")
row = d[0]
for k, v in row.items():
    preview = repr(v)
    if len(preview) > 200:
        preview = preview[:200] + f"... <{type(v).__name__}>"
    print(f"{k:24s} {preview}")
```

> **DỪNG LẠI Ở ĐÂY.** Chạy cell trên, đọc output, rồi mới điền vào bảng dưới. Toàn bộ phần còn lại của dự án phụ thuộc vào việc map đúng.

**File: `docs/dataset-schema-mapping.md`** — tạo ngay sau khi chạy cell trên:

```markdown
# FinChart-Bench → schema nội bộ

Dataset revision: <commit hash từ HF>
Ngày khảo sát: <YYYY-MM-DD>

| Field nội bộ | Cột trong FinChart-Bench | Ghi chú |
|---|---|---|
| sample_id | ??? | nếu không có, tự sinh f"{split}-{idx}" |
| chart_id | ??? | nếu không có, dùng image_sha256 |
| image | ??? | PIL.Image hay đường dẫn? |
| question | ??? | |
| question_type | ??? | giá trị thật là gì: "TF"/"true_false"/0? |
| choices | ??? | list hay string "A) x B) y"? |
| ground_truth | ??? | |

## Giá trị thật của question_type
<paste output Counter ở đây>
```

Tiếp tục notebook sau khi đã điền bảng trên:

```python
# %% [markdown]
# ## Bước 2 — Map sang schema nội bộ
#
# Điền COLUMN_MAP theo docs/dataset-schema-mapping.md.

# %%
COLUMN_MAP = {
    "question": "question",        # <-- sửa theo schema thật
    "image": "image",              # <-- sửa theo schema thật
    "answer": "answer",            # <-- sửa theo schema thật
    "type": "type",                # <-- sửa theo schema thật
}

# Map giá trị question_type thật -> enum nội bộ.
# In Counter trước, rồi điền.
print(Counter(d[COLUMN_MAP["type"]]))

# %%
TYPE_MAP = {
    # "<giá trị thật>": "true_false" | "multiple_choice" | "qa",
}

assert TYPE_MAP, "Điền TYPE_MAP trước khi chạy tiếp"

# %% [markdown]
# ## Bước 3 — Data profile

# %%
from finchart.dataset import image_sha256

records = []
for idx, row in enumerate(d):
    img = row[COLUMN_MAP["image"]]
    sha = image_sha256(img)
    records.append({
        "sample_id": f"{split_name}-{idx}",
        "chart_id": sha,                      # thay bằng cột thật nếu dataset có
        "image_sha256": sha,
        "question_type": TYPE_MAP[row[COLUMN_MAP["type"]]],
        "width": img.width,
        "height": img.height,
        "pixels": img.width * img.height,
        "question_len": len(row[COLUMN_MAP["question"]]),
    })

import pandas as pd
df = pd.DataFrame(records)

profile = {
    "dataset_id": HF_DATASET_ID,
    "split": split_name,
    "n_samples": len(df),
    "n_unique_charts": df["chart_id"].nunique(),
    "by_question_type": df["question_type"].value_counts().to_dict(),
    "image_pixels": {
        "min": int(df["pixels"].min()),
        "p50": int(df["pixels"].median()),
        "p95": int(df["pixels"].quantile(0.95)),
        "max": int(df["pixels"].max()),
    },
    "samples_per_chart": {
        "mean": float(df.groupby("chart_id").size().mean()),
        "max": int(df.groupby("chart_id").size().max()),
    },
}
print(json.dumps(profile, indent=2))
```

### 3.3. Con số quan trọng nhất của cả notebook

`image_pixels.p95` quyết định `max_pixels` của vLLM, và qua đó quyết định có OOM trên A10G hay không.

```python
# %% [markdown]
# ## Bước 4 — Vision token budget
#
# Qwen2.5-VL băm ảnh thành patch 28x28. Số vision token ~= pixels / (28*28),
# sau khi processor resize về khoảng [min_pixels, max_pixels].
# Đây là kiểm tra "có OOM không" TRƯỚC khi load model.

# %%
PATCH = 28 * 28
MAX_PIXELS_CANDIDATES = [1280 * PATCH, 1024 * PATCH, 768 * PATCH, 512 * PATCH]

for mp in MAX_PIXELS_CANDIDATES:
    effective = df["pixels"].clip(upper=mp)
    tokens = effective / PATCH / 4     # Qwen2.5-VL merge 2x2 patch -> chia thêm 4
    print(f"max_pixels={mp//PATCH:5d}*28*28  vision tokens: "
          f"p50={tokens.median():7.0f}  p95={tokens.quantile(0.95):7.0f}  max={tokens.max():7.0f}")
```

**Đọc kết quả:** nếu `p95` vượt quá ~4000 token, `max_model_len=8192` sẽ chật khi cộng thêm prompt + output. Hạ `max_pixels` xuống nấc tiếp theo. Ghi nấc đã chọn vào `model-feasibility.md`.

### 3.4. Chốt evaluation subset

```python
# %% [markdown]
# ## Bước 5 — Evaluation subset
#
# Cố định subset này cho CẢ 3 SPRINT. Sprint 3 sẽ chạy lại đúng subset này
# qua cloud pipeline và so với baseline. Subset đổi = mất khả năng so sánh.
#
# Chia theo chart_id chứ không theo sample, để các câu hỏi cùng một biểu đồ
# không nằm rải rác — tránh leakage nếu về sau có tạo lại data split.

# %%
import random

TARGET_N = 300      # proposal yêu cầu 200-500
SEED = 42

rng = random.Random(SEED)
chart_ids = sorted(df["chart_id"].unique())
rng.shuffle(chart_ids)

selected, subset_rows = set(), []
for cid in chart_ids:
    if len(subset_rows) >= TARGET_N:
        break
    rows = df[df["chart_id"] == cid]
    selected.add(cid)
    subset_rows.extend(rows["sample_id"].tolist())

subset_ids = sorted(subset_rows)[:TARGET_N]
subset_df = df[df["sample_id"].isin(subset_ids)]

print(f"Subset: {len(subset_df)} sample / {subset_df['chart_id'].nunique()} chart")
print(subset_df["question_type"].value_counts())

(DATA_DIR / "eval-subset.json").write_text(json.dumps({
    "seed": SEED,
    "dataset_id": HF_DATASET_ID,
    "split": split_name,
    "sample_ids": subset_ids,
}, indent=2))

profile["eval_subset"] = {
    "n": len(subset_df),
    "n_charts": int(subset_df["chart_id"].nunique()),
    "by_question_type": subset_df["question_type"].value_counts().to_dict(),
}
(DATA_DIR / "profile.json").write_text(json.dumps(profile, indent=2))
```

> **Cảnh báo về cân bằng:** nếu `by_question_type` của subset lệch hẳn (ví dụ 90% true_false), accuracy tổng sẽ vô nghĩa. Nếu lệch, chuyển sang lấy mẫu phân tầng: lấy `TARGET_N // 3` cho mỗi loại. Nhưng vẫn giữ nguyên tắc chọn theo `chart_id`.

### 3.5. Convert và nghiệm thu

```bash
jupytext --to notebook notebooks/01_finchart_eda.py
```

**Nghiệm thu T2 (S1-A1):**
- [ ] `docs/dataset-schema-mapping.md` điền đầy đủ, không còn dấu `???`
- [ ] `data/profile.json` tồn tại
- [ ] `data/eval-subset.json` tồn tại, có `seed`
- [ ] Đã chọn được `max_pixels` dựa trên số liệu, không phải phỏng đoán
- [ ] Restart kernel → Run All → chạy sạch từ đầu

---

## 4. T3 — Shared module `finchart/` (S1-A8)

> Đây là task quan trọng nhất Sprint 1 xét về ảnh hưởng tới Sprint 2. Mọi thứ ở đây sẽ được container SageMaker `import` y nguyên.

### 4.1. Config

**File: `finchart/config.py`**

```python
"""Cấu hình được version hóa. Mọi thay đổi ở đây PHẢI kèm bump version tương ứng."""
from __future__ import annotations

from dataclasses import dataclass, asdict

MODEL_ID = "Qwen/Qwen2.5-VL-7B-Instruct"
MODEL_VERSION = "qwen2.5-vl-7b-instruct"   # ghi vào mọi job record
PROMPT_VERSION = "v1"                      # bump khi sửa prompts.py
PARSER_VERSION = "v1"                      # bump khi sửa parser.py


@dataclass(frozen=True)
class GenerationConfig:
    """Tham số sinh. Giữ nguyên giữa baseline và cloud, nếu không thì không so được."""

    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int = 256
    seed: int = 42

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class EngineConfig:
    """Tham số load vLLM. max_pixels chốt từ EDA notebook (T2)."""

    model: str = MODEL_ID
    max_model_len: int = 8192
    gpu_memory_utilization: float = 0.90
    dtype: str = "bfloat16"
    max_pixels: int = 1280 * 28 * 28    # <-- cập nhật theo kết quả T2
    min_pixels: int = 256 * 28 * 28
    limit_images_per_prompt: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


DEFAULT_GENERATION = GenerationConfig()
DEFAULT_ENGINE = EngineConfig()
```

### 4.2. Prompts

**File: `finchart/prompts.py`**

```python
"""Xây dựng multimodal prompt. Bump PROMPT_VERSION trong config.py khi sửa file này."""
from __future__ import annotations

from finchart.types import QuestionType

SYSTEM_PROMPT = (
    "You are a precise financial chart analyst. "
    "You read the chart carefully and answer using only what the chart shows. "
    "You always follow the requested answer format exactly, with no explanation."
)


def build_instruction(question: str, question_type: QuestionType,
                      choices: list[str] | None = None) -> str:
    """Ràng buộc định dạng đầu ra. Đây là thứ giữ cho parse success rate cao.

    Định dạng ép ở đây phải khớp chính xác regex trong parser.py.
    """
    if question_type == "true_false":
        return (
            f"{question}\n\n"
            "Respond with exactly one word: True or False. "
            "Do not explain."
        )

    if question_type == "multiple_choice":
        if not choices:
            raise ValueError("multiple_choice cần choices")
        letters = [chr(ord("A") + i) for i in range(len(choices))]
        rendered = "\n".join(f"{l}. {c}" for l, c in zip(letters, choices))
        return (
            f"{question}\n\n"
            f"Options:\n{rendered}\n\n"
            f"Respond with exactly one letter from {', '.join(letters)}. "
            "Do not explain."
        )

    if question_type == "qa":
        return (
            f"{question}\n\n"
            "Respond with only the value, including its unit or sign if shown "
            "on the chart. Do not write a sentence. Do not explain."
        )

    raise ValueError(f"question_type không hợp lệ: {question_type}")


def build_messages(question: str, question_type: QuestionType,
                   choices: list[str] | None = None) -> list[dict]:
    """Trả về messages theo chat format của Qwen. Ảnh là placeholder;
    engine sẽ gắn PIL image thật vào qua multi_modal_data."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": build_instruction(question, question_type, choices)},
            ],
        },
    ]
```

### 4.3. Parser

**File: `finchart/parser.py`**

```python
"""Parse output thô của model thành đáp án chuẩn hóa.

Trả về (value, status). status:
  - "ok"          parse được tự tin
  - "recovered"   phải dùng fallback lỏng hơn (đếm riêng để theo dõi prompt drift)
  - "unparseable" bỏ cuộc
"""
from __future__ import annotations

import re

from finchart.types import ParseStatus, QuestionType

_TRUE = re.compile(r"^\s*(true|yes|correct)\b", re.I)
_FALSE = re.compile(r"^\s*(false|no|incorrect)\b", re.I)
_LETTER_STRICT = re.compile(r"^\s*\(?([A-H])\)?[\.\):]?\s*$", re.I)
_LETTER_LOOSE = re.compile(r"\b(?:option|answer(?:\s+is)?)?\s*\(?([A-H])\)?[\.\):]?\b", re.I)

_NUMBER = re.compile(r"[-+]?\$?\s*\d[\d,]*\.?\d*\s*%?")
_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6,
          "billion": 1e9, "b": 1e9, "bn": 1e9, "trillion": 1e12}


def parse_true_false(text: str) -> tuple[str | None, ParseStatus]:
    t = text.strip()
    if _TRUE.match(t):
        return "true", "ok"
    if _FALSE.match(t):
        return "false", "ok"
    # Fallback: model lỡ viết cả câu -> tìm từ khóa ở bất kỳ đâu.
    low = t.lower()
    has_t, has_f = "true" in low, "false" in low
    if has_t and not has_f:
        return "true", "recovered"
    if has_f and not has_t:
        return "false", "recovered"
    return None, "unparseable"


def parse_multiple_choice(text: str, n_choices: int) -> tuple[str | None, ParseStatus]:
    valid = {chr(ord("A") + i) for i in range(n_choices)}
    m = _LETTER_STRICT.match(text)
    if m and m.group(1).upper() in valid:
        return m.group(1).upper(), "ok"
    m = _LETTER_LOOSE.search(text)
    if m and m.group(1).upper() in valid:
        return m.group(1).upper(), "recovered"
    return None, "unparseable"


def parse_qa(text: str) -> tuple[str | None, ParseStatus]:
    """Giữ nguyên dạng chuỗi đã trim. So sánh số để cho metrics.py lo."""
    t = text.strip().strip(".").strip()
    if not t:
        return None, "unparseable"
    status: ParseStatus = "ok" if len(t) <= 40 else "recovered"
    return t, status


def parse(text: str, question_type: QuestionType,
          n_choices: int = 0) -> tuple[str | None, ParseStatus]:
    if question_type == "true_false":
        return parse_true_false(text)
    if question_type == "multiple_choice":
        return parse_multiple_choice(text, n_choices)
    return parse_qa(text)


def to_number(s: str) -> float | None:
    """'$1.2 billion' -> 1.2e9 ; '(3.5)' -> -3.5 (dấu ngoặc kế toán) ; '45%' -> 45.0"""
    if s is None:
        return None
    raw = s.strip()
    negative = raw.startswith("(") and raw.endswith(")")
    m = _NUMBER.search(raw)
    if not m:
        return None
    token = m.group(0).replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        val = float(token)
    except ValueError:
        return None
    for word, mult in _SCALE.items():
        if re.search(rf"\b{word}\b", raw, re.I):
            val *= mult
            break
    return -val if negative else val
```

### 4.4. Metrics

**File: `finchart/metrics.py`**

```python
"""Chấm điểm. Quy tắc so sánh QA là một QUYẾT ĐỊNH, phải ghi vào báo cáo."""
from __future__ import annotations

from collections import defaultdict

from finchart.parser import to_number
from finchart.types import QuestionType

QA_RELATIVE_TOLERANCE = 0.05   # 5%. Ghi con số này vào functional-benchmark.md.


def is_correct(pred: str | None, truth: str, question_type: QuestionType) -> bool:
    if pred is None:
        return False

    if question_type == "true_false":
        return pred.strip().lower() == truth.strip().lower()

    if question_type == "multiple_choice":
        return pred.strip().upper() == truth.strip().upper()

    # QA: thử so số trước, vì "1.2 billion" và "1200000000" là cùng một đáp án.
    p, t = to_number(pred), to_number(truth)
    if p is not None and t is not None:
        if t == 0:
            return abs(p) < 1e-9
        return abs(p - t) / abs(t) <= QA_RELATIVE_TOLERANCE
    return pred.strip().lower() == truth.strip().lower()


def score(predictions: list[dict]) -> dict:
    """predictions: các dict theo schema của predictions-baseline.jsonl."""
    by_type = defaultdict(lambda: {"n": 0, "correct": 0})
    parse_status = defaultdict(int)
    n_correct = 0

    for p in predictions:
        qt = p["question_type"]
        by_type[qt]["n"] += 1
        parse_status[p["parse_status"]] += 1
        if p["correct"]:
            by_type[qt]["correct"] += 1
            n_correct += 1

    n = len(predictions)
    return {
        "n": n,
        "overall_accuracy": n_correct / n if n else 0.0,
        "by_question_type": {
            qt: {"n": v["n"], "accuracy": v["correct"] / v["n"] if v["n"] else 0.0}
            for qt, v in sorted(by_type.items())
        },
        "parse_status": dict(parse_status),
        "parse_success_rate": (
            (parse_status["ok"] + parse_status["recovered"]) / n if n else 0.0
        ),
        "strict_parse_rate": parse_status["ok"] / n if n else 0.0,
        "qa_relative_tolerance": QA_RELATIVE_TOLERANCE,
    }
```

### 4.5. Engine

**File: `finchart/engine.py`**

```python
"""Wrapper vLLM. Đây CHÍNH XÁC là code sẽ chạy trong container SageMaker ở Sprint 2.

Notebook baseline và container phải cho ra cùng kết quả trên cùng input,
nếu không thì so sánh Sprint 3 vô nghĩa.
"""
from __future__ import annotations

import threading
import time

from PIL import Image

from finchart.config import DEFAULT_ENGINE, DEFAULT_GENERATION, EngineConfig, GenerationConfig
from finchart.parser import parse
from finchart.prompts import build_messages
from finchart.types import QuestionType


class VLMEngine:
    """Load model một lần, phục vụ nhiều request.

    KHÔNG thread-safe: vLLM LLM class không cho phép gọi generate() đồng thời.
    Ta serialize bằng lock. Đây là quyết định có chủ ý — proposal đặt throughput
    ngoài mục tiêu. Muốn tăng concurrency sau này thì đổi sang AsyncLLMEngine,
    và khi đó mới nới max_concurrent_invocations_per_instance ở SageMaker.
    """

    def __init__(self, engine_config: EngineConfig = DEFAULT_ENGINE,
                 model_path: str | None = None):
        from transformers import AutoProcessor
        from vllm import LLM

        self.config = engine_config
        self._lock = threading.Lock()
        # model_path cho phép container trỏ vào /opt/ml/model thay vì kéo từ HF.
        source = model_path or engine_config.model

        t0 = time.perf_counter()
        self.processor = AutoProcessor.from_pretrained(
            source,
            min_pixels=engine_config.min_pixels,
            max_pixels=engine_config.max_pixels,
        )
        self.llm = LLM(
            model=source,
            max_model_len=engine_config.max_model_len,
            gpu_memory_utilization=engine_config.gpu_memory_utilization,
            dtype=engine_config.dtype,
            limit_mm_per_prompt={"image": engine_config.limit_images_per_prompt},
            mm_processor_kwargs={
                "min_pixels": engine_config.min_pixels,
                "max_pixels": engine_config.max_pixels,
            },
        )
        self.load_seconds = time.perf_counter() - t0

    def warmup(self) -> None:
        """Chạy một inference giả để CUDA graph / allocator ổn định trước traffic thật.
        Ở Sprint 2 việc này xảy ra trước khi /ping trả 200."""
        dummy = Image.new("RGB", (448, 448), color="white")
        self.infer(dummy, "What color is this image?", "qa")

    def infer(self, image: Image.Image, question: str, question_type: QuestionType,
              choices: list[str] | None = None,
              generation: GenerationConfig = DEFAULT_GENERATION) -> dict:
        from vllm import SamplingParams

        t_start = time.perf_counter()

        messages = build_messages(question, question_type, choices)
        prompt = self.processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        t_prompt = time.perf_counter()

        sampling = SamplingParams(
            temperature=generation.temperature,
            top_p=generation.top_p,
            max_tokens=generation.max_tokens,
            seed=generation.seed,
        )

        with self._lock:
            outputs = self.llm.generate(
                {"prompt": prompt, "multi_modal_data": {"image": image.convert("RGB")}},
                sampling_params=sampling,
            )
        t_infer = time.perf_counter()

        out = outputs[0]
        raw = out.outputs[0].text.strip()
        parsed, status = parse(raw, question_type, len(choices) if choices else 0)

        return {
            "raw_output": raw,
            "parsed_answer": parsed,
            "parse_status": status,
            "prompt_tokens": len(out.prompt_token_ids),
            "output_tokens": len(out.outputs[0].token_ids),
            "finish_reason": out.outputs[0].finish_reason,
            "timings_ms": {
                "prompt_build": round((t_prompt - t_start) * 1000, 2),
                "inference": round((t_infer - t_prompt) * 1000, 2),
                "total": round((time.perf_counter() - t_start) * 1000, 2),
            },
        }
```

> **`finish_reason` là chỉ báo sớm:** nếu nhiều sample trả `"length"`, model đang viết dài dòng thay vì trả lời ngắn → prompt chưa đủ chặt, và parse rate sẽ tụt. Sửa prompt, đừng tăng `max_tokens`.

### 4.6. Unit test

**File: `tests/unit/test_parser.py`**

```python
import pytest

from finchart.metrics import is_correct
from finchart.parser import parse_multiple_choice, parse_qa, parse_true_false, to_number


@pytest.mark.parametrize("text,expected,status", [
    ("True", "true", "ok"),
    ("false", "false", "ok"),
    ("  TRUE  ", "true", "ok"),
    ("Yes", "true", "ok"),
    ("The statement is true based on the chart.", "true", "recovered"),
    ("It is neither clearly true nor false", None, "unparseable"),
    ("", None, "unparseable"),
])
def test_true_false(text, expected, status):
    assert parse_true_false(text) == (expected, status)


@pytest.mark.parametrize("text,n,expected,status", [
    ("B", 4, "B", "ok"),
    ("(C)", 4, "C", "ok"),
    ("D.", 4, "D", "ok"),
    ("The answer is A", 4, "A", "recovered"),
    ("E", 4, None, "unparseable"),          # ngoài phạm vi lựa chọn
    ("I cannot tell", 4, None, "unparseable"),
])
def test_multiple_choice(text, n, expected, status):
    assert parse_multiple_choice(text, n) == (expected, status)


@pytest.mark.parametrize("text,expected", [
    ("$1.2 billion", 1.2e9),
    ("1,234.5", 1234.5),
    ("45%", 45.0),
    ("(3.5)", -3.5),          # dấu ngoặc kế toán = số âm
    ("-7", -7.0),
    ("120 million", 120e6),
    ("no data", None),
])
def test_to_number(text, expected):
    assert to_number(text) == expected


def test_qa_numeric_tolerance():
    assert is_correct("1.21 billion", "1.2 billion", "qa")      # trong 5%
    assert not is_correct("1.5 billion", "1.2 billion", "qa")   # ngoài 5%
    assert is_correct("$1,200,000,000", "1.2 billion", "qa")    # khác đơn vị, cùng giá trị


def test_qa_zero_ground_truth():
    assert is_correct("0", "0", "qa")
    assert not is_correct("1", "0", "qa")
```

```bash
pytest tests/unit -v
```

**Nghiệm thu T3 (S1-A8):** `pytest tests/unit` xanh. Notebook baseline (T4) chỉ được `import` từ `finchart`, không định nghĩa prompt/parser cục bộ.

---

## 5. T4 — Baseline inference (S1-A2, S1-A3)

**File: `notebooks/02_vlm_baseline.py`**

```python
# %% [markdown]
# # 02 — VLM Baseline: Qwen2.5-VL-7B trên FinChart-Bench
#
# Notebook này KHÔNG chứa logic. Mọi thứ nằm ở finchart/. Nếu bạn thấy mình
# đang viết prompt hay regex ở đây, dừng lại và đưa nó vào module.

# %%
import json
import sys
from pathlib import Path

sys.path.insert(0, "..")

from datasets import load_dataset

from finchart.config import DEFAULT_ENGINE, DEFAULT_GENERATION, MODEL_VERSION, PARSER_VERSION, PROMPT_VERSION
from finchart.dataset import HF_DATASET_ID, image_sha256
from finchart.engine import VLMEngine
from finchart.metrics import is_correct, score

DATA_DIR = Path("../data")
subset = json.loads((DATA_DIR / "eval-subset.json").read_text())
print(f"Subset: {len(subset['sample_ids'])} sample")

# %% [markdown]
# ## Load model
# Lần đầu sẽ tải ~16GB từ HuggingFace. Ghi lại load time — con số này quyết định
# container_startup_health_check_timeout_in_seconds ở Sprint 2.

# %%
engine = VLMEngine(DEFAULT_ENGINE)
print(f"Model load: {engine.load_seconds:.1f}s")

engine.warmup()
print("Warmup xong")
```

> **GHI LẠI `engine.load_seconds`.** Đây là input trực tiếp cho Terraform ở Sprint 2. Trên EC2 nó sẽ khác local (đọc từ S3 thay vì disk), nhưng đây là mốc dưới.

```python
# %% [markdown]
# ## Chạy baseline
#
# Ghi từng dòng ra file NGAY sau mỗi sample. 300 sample x ~5-15s = 25-75 phút;
# nếu crash ở sample 280 mà chưa ghi gì thì mất trắng.

# %%
ds = load_dataset(HF_DATASET_ID)
split_name = subset["split"]
d = ds[split_name]

COLUMN_MAP = {...}   # copy từ notebook 01
TYPE_MAP = {...}     # copy từ notebook 01

wanted = set(subset["sample_ids"])
out_path = DATA_DIR / "predictions-baseline.jsonl"

# Resume được: bỏ qua các sample đã có trong file.
done = set()
if out_path.exists():
    for line in out_path.read_text().splitlines():
        if line.strip():
            done.add(json.loads(line)["sample_id"])
    print(f"Đã có {len(done)} sample, resume")

# %%
import traceback
from datetime import datetime, timezone

with out_path.open("a", encoding="utf-8") as f:
    for idx, row in enumerate(d):
        sample_id = f"{split_name}-{idx}"
        if sample_id not in wanted or sample_id in done:
            continue

        img = row[COLUMN_MAP["image"]]
        qtype = TYPE_MAP[row[COLUMN_MAP["type"]]]
        question = row[COLUMN_MAP["question"]]
        choices = row.get(COLUMN_MAP.get("choices")) if COLUMN_MAP.get("choices") else None
        truth = str(row[COLUMN_MAP["answer"]])

        record = {
            "sample_id": sample_id,
            "chart_id": image_sha256(img),
            "image_sha256": image_sha256(img),
            "question": question,
            "question_type": qtype,
            "choices": choices,
            "ground_truth": truth,
            "model_version": MODEL_VERSION,
            "prompt_version": PROMPT_VERSION,
            "parser_version": PARSER_VERSION,
            "engine_config": DEFAULT_ENGINE.to_dict(),
            "generation_config": DEFAULT_GENERATION.to_dict(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            result = engine.infer(img, question, qtype, choices, DEFAULT_GENERATION)
            record.update(result)
            record["status"] = "completed"
            record["correct"] = is_correct(result["parsed_answer"], truth, qtype)
        except Exception as e:
            # Sample lỗi vẫn phải có dòng, nếu không sẽ không đếm được failure rate.
            record.update({
                "status": "failed",
                "error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc()[-2000:],
                "raw_output": None, "parsed_answer": None,
                "parse_status": "unparseable", "correct": False,
            })
            print(f"[FAIL] {sample_id}: {e}")

        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()

        if len(done) % 25 == 0:
            print(f"  {sample_id} -> {record.get('parsed_answer')!r} "
                  f"({record.get('timings_ms', {}).get('total', 0):.0f}ms)")
        done.add(sample_id)

print(f"Xong: {len(done)} sample")
```

### 5.1. Chấm điểm

```python
# %% [markdown]
# ## Kết quả
# Toàn bộ phần này đọc từ file — chạy lại được mà KHÔNG cần inference lại.
# Đây chính là tiêu chí nghiệm thu của S1-A3.

# %%
preds = [json.loads(l) for l in out_path.read_text(encoding="utf-8").splitlines() if l.strip()]
completed = [p for p in preds if p["status"] == "completed"]

report = score(completed)
report["job_completion_rate"] = len(completed) / len(preds)
report["n_failed"] = len(preds) - len(completed)
print(json.dumps(report, indent=2))

(DATA_DIR / "baseline-report.json").write_text(json.dumps(report, indent=2))

# %%
import numpy as np
lat = np.array([p["timings_ms"]["total"] for p in completed])
print(f"Latency ms — p50={np.percentile(lat,50):.0f} "
      f"p95={np.percentile(lat,95):.0f} max={lat.max():.0f}")

vt = np.array([p["prompt_tokens"] for p in completed])
print(f"Prompt tokens — p50={np.percentile(vt,50):.0f} p95={np.percentile(vt,95):.0f} "
      f"max={vt.max():.0f}  (max_model_len={DEFAULT_ENGINE.max_model_len})")

# %% [markdown]
# ## Nhìn vào các sample parse hỏng
# Đây là nơi tìm ra lỗi prompt. Đừng bỏ qua bước này.

# %%
bad = [p for p in completed if p["parse_status"] != "ok"][:15]
for p in bad:
    print(f"[{p['question_type']}] {p['parse_status']}")
    print(f"  Q: {p['question'][:90]}")
    print(f"  raw: {p['raw_output'][:160]!r}")
    print(f"  -> {p['parsed_answer']!r} | truth: {p['ground_truth']!r}\n")
```

### 5.2. Diễn giải kết quả

| Quan sát | Nghĩa là gì | Làm gì |
|---|---|---|
| `strict_parse_rate` < 0.85 | Prompt chưa đủ chặt | Sửa `build_instruction`, bump `PROMPT_VERSION`, chạy lại |
| Nhiều `finish_reason == "length"` | Model viết dài dòng | Sửa prompt, **không** tăng `max_tokens` |
| `prompt_tokens` p95 gần `max_model_len` | Sắp OOM trên A10G | Hạ `max_pixels` một nấc, chạy lại |
| TF accuracy ≈ 0.5 | Model đoán bừa | Kiểm tra map ground truth có đúng không, trước khi đổ lỗi cho model |
| QA accuracy rất thấp nhưng raw output nhìn hợp lý | Lỗi so sánh, không phải lỗi model | Xem lại `to_number` và tolerance |

> **Bẫy hay gặp nhất:** TF accuracy ~50% thường không phải model dốt, mà là `TYPE_MAP`/`COLUMN_MAP` map sai, hoặc ground truth ở dataset là `"0"`/`"1"` chứ không phải `"True"`/`"False"`. Kiểm tra 5 sample bằng mắt trước khi kết luận.

**Nghiệm thu T4 (S1-A2, S1-A3):**
- [ ] ≥ 200 sample có kết quả (proposal yêu cầu 200–500)
- [ ] `job_completion_rate` ≥ 0.95
- [ ] Có accuracy tách theo từng nhóm câu hỏi
- [ ] `strict_parse_rate` ≥ 0.85
- [ ] `predictions-baseline.jsonl` tính lại được metric mà không cần GPU

---

## 6. T5 — Model feasibility (S1-A4)

**File: `docs/model-feasibility.md`**

```markdown
# Model Feasibility Report

**Ngày:** <YYYY-MM-DD> · **Quyết định:** Go / Adjust / No-Go

## 1. Cấu hình đã kiểm chứng

| Hạng mục | Giá trị | Nguồn |
|---|---|---|
| Model | Qwen/Qwen2.5-VL-7B-Instruct | |
| Revision | <commit hash trên HF> | pin cứng ở Sprint 2 |
| License | Apache 2.0 | cho phép dùng thương mại |
| vLLM | <version từ T1> | pin vào Dockerfile |
| transformers | <version từ T1> | pin vào Dockerfile |
| dtype | bfloat16 | |
| max_model_len | 8192 | |
| max_pixels | <chốt từ T2> | |
| gpu_memory_utilization | 0.90 | |

## 2. Số đo thực tế

| Chỉ số | Local (<tên GPU>) | Ghi chú |
|---|---|---|
| Model load | <s> | mốc dưới cho health check timeout |
| Warmup | <s> | |
| VRAM peak | <GB> | `nvidia-smi` lúc đang chạy |
| Latency p50 / p95 | <ms> / <ms> | |
| Prompt tokens p95 | <n> | so với max_model_len 8192 |

## 3. Chất lượng trên eval subset (n=<N>)

| Nhóm | n | Accuracy |
|---|---|---|
| Overall | | |
| true_false | | |
| multiple_choice | | |
| qa | | |

Parse success (ok + recovered): <x>% · Strict (ok): <y>%
QA relative tolerance: 5%

## 4. Ước tính cloud

| Hạng mục | Giá trị |
|---|---|
| Instance | ml.g5.2xlarge (1×A10G 24GB, 8 vCPU, 32GB RAM) |
| Giá on-demand | $<X>/giờ — **kiểm chứng tại AWS Pricing tại thời điểm chạy** |
| Service quota cần | "ml.g5.2xlarge for asynchronous inference endpoint usage" ≥ 1 |
| Trạng thái quota | Đã có / Đã request ngày <date> |
| Chi phí 300-sample benchmark | ~<N> phút × $<X>/giờ = $<Y> |
| Chi phí idle | $0 — scale-to-zero (MinCapacity=0) |

## 5. Quyết định

**<Go / Adjust / No-Go>**

Lý do: <...>

Nếu Adjust, thay đổi cụ thể: <...>
```

> **Làm ngay tuần 1, đừng để cuối sprint:** kiểm tra service quota GPU cho SageMaker async. Quota mặc định cho GPU inference thường là **0**, và AWS có thể mất vài ngày để duyệt. Nếu đợi đến Sprint 2 mới phát hiện, cả sprint đứng hình.
>
> ```bash
> aws service-quotas list-service-quotas --service-code sagemaker \
>   --query "Quotas[?contains(QuotaName, 'g5.2xlarge')].[QuotaName,Value]" \
>   --output table
> ```
> Tìm dòng có chữ `asynchronous inference endpoint usage`. Nếu `Value` = 0 → request tăng lên 1 (hoặc 2 để có chỗ update endpoint) ngay hôm nay.

---

## 7. T6 — Architecture v1 và ADR (S1-A5, S1-A6)

### 7.1. Sai lệch có chủ ý so với sơ đồ trong proposal

Sơ đồ proposal vẽ `U → SB → L`, tức Supabase gọi Submit Lambda. Guide này đề xuất luồng khác, và đây là quyết định cần được ADR ghi lại:

```
Write path:  Client → Lambda Function URL (create-job) → Supabase (insert) + presigned S3 URL
Upload:      Client → PUT trực tiếp lên S3
Trigger:     S3 ObjectCreated event → Submit Lambda → invoke_endpoint_async
Result:      SageMaker → SNS → Result Lambda → Supabase (update)
Read path:   Client → Supabase trực tiếp (RLS + Realtime), không qua AWS
```

**Vì sao đổi:**

1. **Hướng của secret.** Nếu Supabase gọi AWS, phải nhét AWS access key tĩnh vào Supabase secrets. Nếu AWS gọi Supabase, Lambda dùng IAM role (không có key tĩnh) và Supabase service key nằm trong AWS Secrets Manager. Một chiều secret, ít bề mặt tấn công hơn — khớp mục tiêu "least-privilege IAM" ở mục 6.2 proposal.
2. **Một ngôn ngữ.** Edge Function là Deno/TypeScript; Lambda là Python. Chọn Lambda thì cả write path dùng chung `finchart/` và cùng một bộ test.
3. **Terraform bao trọn.** Edge Function deploy bằng Supabase CLI, nằm ngoài Terraform → mất tính "một lệnh apply".
4. **S3 event thay cho lời gọi submit.** Client upload xong là hệ thống tự chạy. Bỏ được một round-trip và bỏ luôn trạng thái "đã tạo job nhưng quên submit".
5. **Supabase vẫn giữ đúng vai trò mạnh nhất của nó:** Auth + RLS + Realtime cho read path. Client subscribe thẳng vào bảng `jobs`, không cần polling qua AWS.

**Đánh đổi:** thêm một Lambda Function URL công khai phải tự verify JWT của Supabase. Chấp nhận được, và sẽ được xử lý cụ thể ở Sprint 2.

**Trạng thái mới phát sinh:** vì client có thể xin presigned URL rồi không upload, job sẽ kẹt ở `pending` mãi. Cần một reaper theo lịch để hết hạn chúng — đưa vào Sprint 3 (S3-A4).

> Nếu bạn muốn bám sát sơ đồ proposal, dùng Edge Function + `aws4fetch` để ký SigV4. Vẫn chạy được. Nhưng hãy ghi rõ lựa chọn vào ADR-002 kèm lý do.

### 7.2. Sequence flow

**File: `docs/architecture-v1.md`** — đưa sơ đồ này vào:

````markdown
```mermaid
sequenceDiagram
    participant C as Web Client
    participant SB as Supabase (Auth + PG)
    participant API as Lambda: create-job
    participant S3 as Amazon S3
    participant SUB as Lambda: submit-job
    participant SM as SageMaker Async
    participant SNS as SNS success/error
    participant RES as Lambda: result-handler

    C->>SB: sign in
    SB-->>C: JWT
    C->>API: POST /jobs {question, type, choices, image_sha256} + JWT
    API->>API: verify JWT (JWKS) · validate · tính idempotency_key
    API->>SB: INSERT jobs (pending) ON CONFLICT (idempotency_key) DO NOTHING
    alt job đã tồn tại
        SB-->>API: job cũ
        API-->>C: 200 {job_id, duplicate: true}
    else job mới
        SB-->>API: job_id
        API-->>C: 201 {job_id, upload_url (presigned PUT, 15m)}
        C->>S3: PUT uploads/{job_id}.png
        S3-->>SUB: ObjectCreated event
        SUB->>SB: SELECT job WHERE id = job_id
        SUB->>S3: PUT payloads/{job_id}.json
        SUB->>SM: invoke_endpoint_async(InferenceId=job_id, InputLocation=payload_uri)
        SUB->>SB: UPDATE status = submitted, inference_id = job_id
        SM->>S3: GET payload · GET image
        SM->>SM: vLLM inference
        SM->>S3: PUT outputs/{...}.out
        SM->>SNS: notification {inferenceId, outputLocation, invocationStatus}
        SNS->>RES: trigger
        RES->>S3: GET output
        RES->>SB: UPDATE status = completed|failed + result + trace
        SB-->>C: Realtime push
    end
```
````

### 7.3. Cơ chế correlation — điểm cốt lõi

> Đây là chi tiết kỹ thuật quan trọng nhất của toàn bộ kiến trúc, cần nêu rõ trong `architecture-v1.md`.

SNS notification của SageMaker chứa field `inferenceId` — **và đó chính là giá trị `InferenceId` mà ta truyền vào `invoke_endpoint_async`**. Vì vậy:

**Truyền `job_id` (UUID) làm `InferenceId`.**

Hệ quả: Result Lambda map thẳng `sns.inferenceId → jobs.id`, không cần bảng mapping, không cần parse S3 key, không cần lookup phụ. Nếu để SageMaker tự sinh `InferenceId`, sẽ phải lưu ngược lại `inference_id → job_id` và mở ra một cửa sổ race (notification có thể về trước khi ghi xong mapping).

Ràng buộc: `InferenceId` tối đa 64 ký tự. UUID là 36 → an toàn.

Định dạng SNS notification (đã kiểm chứng từ tài liệu AWS):

```json
{
  "awsRegion": "ap-southeast-1",
  "eventTime": "2022-01-25T22:46:00.608Z",
  "receivedTime": "2022-01-25T22:46:00.455Z",
  "invocationStatus": "Completed",
  "requestParameters": {
    "contentType": "application/json",
    "endpointName": "finchart-vlm-async",
    "inputLocation": "s3://.../payloads/<job_id>.json"
  },
  "responseParameters": {
    "contentType": "application/json",
    "outputLocation": "s3://.../outputs/<uuid>.out"
  },
  "inferenceId": "<job_id ta truyền vào>",
  "eventVersion": "1.0",
  "eventSource": "aws:sagemaker",
  "eventName": "InferenceResult"
}
```

Với failure, `invocationStatus` khác `"Completed"` và có thêm `failureReason`.

### 7.4. Trust boundary

Ghi vào `architecture-v1.md`:

| Ranh giới | Ai qua được | Cơ chế |
|---|---|---|
| Client → create-job Lambda | User đã đăng nhập | Supabase JWT verify qua JWKS |
| Client → S3 | Chỉ đúng một key, 15 phút | Presigned PUT, giới hạn content-length |
| Client → Supabase read | Chỉ job của chính mình | RLS `auth.uid() = user_id` |
| Lambda → Supabase write | Service role | Key trong AWS Secrets Manager |
| SageMaker → S3 | Chỉ prefix của dự án | IAM execution role |
| SNS → Result Lambda | Chỉ topic của dự án | Lambda resource policy |

**Failure point cần liệt kê:**

| # | Hỏng ở đâu | Hệ quả | Xử lý ở sprint nào |
|---|---|---|---|
| 1 | Client xin URL rồi không upload | Job kẹt `pending` | Reaper theo lịch (S3) |
| 2 | Submit Lambda lỗi sau khi invoke | Job kẹt `submitted` dù SM đang chạy | Result Lambda vẫn về được vì dùng job_id (S2) |
| 3 | SageMaker inference lỗi | SNS error topic | Result Lambda → `failed` (S2) |
| 4 | Result Lambda lỗi | Job kẹt `submitted` | Lambda retry + DLQ (S2/S3) |
| 5 | Container OOM | 500 → SNS error | `failed` + trace (S3) |
| 6 | Vượt InvocationTimeoutSeconds | SNS error | `failed` + timeout code (S3) |
| 7 | SNS gửi trùng notification | Ghi đè kết quả | Update có điều kiện trên status (S2) |

> Điểm 7 là thật, không phải giả định: SNS đảm bảo **at-least-once**, nên Result Lambda **phải** idempotent. Sprint 2 xử lý bằng `UPDATE ... WHERE status NOT IN ('completed','failed')`.

### 7.5. ADR

**File: `docs/adr/001-sagemaker-async.md`**

```markdown
# ADR-001: SageMaker Asynchronous Inference cho VLM serving

**Trạng thái:** Accepted · **Ngày:** <YYYY-MM-DD>

## Bối cảnh

Cần phục vụ Qwen2.5-VL-7B trên GPU. Inference 5–20s/request, quá dài để giữ
HTTP connection. Workload là burst (chạy benchmark rồi im), 6 tuần, một người làm,
ngân sách hạn chế. Latency KHÔNG phải mục tiêu (mục 1 proposal).

## Các phương án đã xét

| Phương án | Ưu | Nhược |
|---|---|---|
| **SageMaker Async** (chọn) | Hàng đợi có sẵn; scale-to-zero → idle $0; SNS callback sẵn; Terraform hỗ trợ đủ | Cold start 5–10 phút; phải theo container contract; kém linh hoạt |
| SageMaker Real-time | Đơn giản nhất | **Timeout 60s ở /invocations**; không scale-to-zero → GPU chạy 24/7 |
| ECS/EC2 GPU + SQS | Toàn quyền kiểm soát | Phải tự làm queue, autoscale, health check, DLQ; nhiều tuần công |
| Bedrock / API bên thứ ba | Không phải vận hành | Không chứng minh được năng lực hạ tầng — chính là đề tài |

## Quyết định

Dùng **SageMaker Asynchronous Inference** + custom container chạy vLLM.

## Lý do

1. **Real-time bị loại vì lý do kỹ thuật cứng.** Tài liệu AWS: container phải trả
   lời `/invocations` trong 60 giây. VLM đọc chart độ phân giải cao có thể vượt.
   Async cho tới `InvocationTimeoutSeconds` = 3600s.
2. **Scale-to-zero là thứ giữ dự án trong ngân sách.** Async là lựa chọn SageMaker
   duy nhất cho `MinCapacity = 0`. GPU idle = $0. Real-time thì đốt tiền 24/7.
3. **Hàng đợi được cấp sẵn.** Không cần SQS riêng (khớp mục 7 proposal).
4. **Callback được cấp sẵn.** SNS success/error topic là hợp đồng có sẵn của service.

## Hệ quả

**Tích cực:** idle $0; không tự viết queue; backlog có sẵn metric CloudWatch
(`ApproximateBacklogSizePerInstance`, `HasBacklogWithoutCapacity`); Terraform khai báo trọn.

**Tiêu cực / phải sống chung:**
- Cold start từ 0 instance: khởi tạo instance + kéo model từ S3 + vLLM load ≈ 5–10 phút.
  Chấp nhận được vì latency ngoài mục tiêu. Phải nói rõ với người xem demo.
- Health check mặc định fail sau 8 phút → **bắt buộc** set
  `container_startup_health_check_timeout_in_seconds`. Nếu quên, endpoint sẽ ở trạng thái Failed.
- Container phải nghe port 8080 với `/ping` + `/invocations`, chạy bằng `docker run <image> serve`.
- SNS at-least-once → Result Lambda bắt buộc idempotent.

## Runtime: vLLM vs Transformers

Chọn **vLLM**: hỗ trợ Qwen2.5-VL sẵn, quản lý KV cache tốt, `max_pixels` chỉnh được
qua `mm_processor_kwargs`. Dùng offline `LLM` class trong FastAPI thay vì dựng
OpenAI-compatible server — bớt một tầng process.

Dùng `LLM` class kéo theo ràng buộc: không thread-safe. Ta serialize bằng lock và
đặt `max_concurrent_invocations_per_instance = 1`. Chủ ý, vì throughput ngoài mục tiêu.
Nâng cấp sau: đổi sang `AsyncLLMEngine` rồi mới nới concurrency.

**Fallback:** nếu vLLM không build được trong container SageMaker trong 3 ngày,
chuyển sang Transformers handler. **Kiến trúc cloud không đổi** — chỉ nội dung
`finchart/engine.py` đổi. Đây chính là lý do engine được cô lập sau một interface.

## Fallback ECS

Nếu container không đáp ứng được contract của SageMaker trong thời gian cho phép,
chuyển sang ECS GPU + SQS + worker. Ước tính thêm 1–1.5 tuần. Đặt hạn chót:
**cuối tuần 3**. Qua mốc đó mà endpoint chưa InService → kích hoạt fallback.
```

---

## 8. T7 — Inference contract (S1-A7)

Một file duy nhất, ba bên cùng đọc: notebook, Lambda và container.

**File: `schemas/inference-contract.json`**

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://finchart-vlm/schemas/inference-contract.json",
  "title": "FinChart VLM Inference Contract",
  "version": "1.0.0",
  "description": "Hợp đồng dùng chung giữa web client, create-job Lambda, submit-job Lambda, SageMaker container và result-handler Lambda.",

  "$defs": {
    "questionType": {
      "type": "string",
      "enum": ["true_false", "multiple_choice", "qa"]
    },

    "jobStatus": {
      "type": "string",
      "enum": ["pending", "submitted", "processing", "completed", "failed"],
      "description": "pending: job đã tạo, chờ upload ảnh. submitted: đã gọi SageMaker. processing: container đã nhận (best-effort, có thể bị bỏ qua). completed/failed: trạng thái cuối, không đổi nữa."
    },

    "errorCode": {
      "type": "string",
      "enum": [
        "VALIDATION_ERROR",
        "IMAGE_TOO_LARGE",
        "IMAGE_CORRUPT",
        "UNSUPPORTED_FORMAT",
        "UPLOAD_EXPIRED",
        "SUBMIT_FAILED",
        "INFERENCE_ERROR",
        "INFERENCE_TIMEOUT",
        "OUT_OF_MEMORY",
        "CALLBACK_ERROR",
        "INTERNAL_ERROR"
      ]
    },

    "createJobRequest": {
      "type": "object",
      "description": "Client -> POST /jobs",
      "required": ["question", "question_type", "image_sha256", "image_content_type", "image_bytes"],
      "additionalProperties": false,
      "properties": {
        "question":           { "type": "string", "minLength": 1, "maxLength": 2000 },
        "question_type":      { "$ref": "#/$defs/questionType" },
        "choices": {
          "type": ["array", "null"],
          "items": { "type": "string", "minLength": 1, "maxLength": 500 },
          "minItems": 2,
          "maxItems": 8
        },
        "image_sha256":       { "type": "string", "pattern": "^[a-f0-9]{64}$" },
        "image_content_type": { "type": "string", "enum": ["image/png", "image/jpeg", "image/webp"] },
        "image_bytes":        { "type": "integer", "minimum": 1, "maximum": 10485760 },
        "client_request_id":  { "type": "string", "maxLength": 64 }
      },
      "allOf": [{
        "if": { "properties": { "question_type": { "const": "multiple_choice" } } },
        "then": { "required": ["choices"], "properties": { "choices": { "type": "array" } } }
      }]
    },

    "createJobResponse": {
      "type": "object",
      "required": ["job_id", "status", "duplicate"],
      "properties": {
        "job_id":     { "type": "string", "format": "uuid" },
        "status":     { "$ref": "#/$defs/jobStatus" },
        "duplicate":  { "type": "boolean", "description": "true = trúng idempotency key, KHÔNG có inference mới" },
        "upload_url": { "type": ["string", "null"], "description": "Presigned PUT, hết hạn 15 phút. null khi duplicate." },
        "upload_expires_at": { "type": ["string", "null"], "format": "date-time" }
      }
    },

    "inferencePayload": {
      "type": "object",
      "description": "submit-job Lambda -> S3 -> container /invocations. Ảnh truyền bằng S3 URI chứ không nhúng base64: payload nhỏ, đọc log dễ, và mở đường cho cache theo image_sha256.",
      "required": ["job_id", "image_s3_uri", "question", "question_type", "prompt_version", "generation"],
      "additionalProperties": false,
      "properties": {
        "job_id":         { "type": "string", "format": "uuid" },
        "image_s3_uri":   { "type": "string", "pattern": "^s3://" },
        "image_sha256":   { "type": "string", "pattern": "^[a-f0-9]{64}$" },
        "question":       { "type": "string" },
        "question_type":  { "$ref": "#/$defs/questionType" },
        "choices":        { "type": ["array", "null"], "items": { "type": "string" } },
        "prompt_version": { "type": "string" },
        "generation": {
          "type": "object",
          "required": ["temperature", "max_tokens"],
          "properties": {
            "temperature": { "type": "number", "minimum": 0, "maximum": 2 },
            "top_p":       { "type": "number", "minimum": 0, "maximum": 1 },
            "max_tokens":  { "type": "integer", "minimum": 1, "maximum": 2048 },
            "seed":        { "type": "integer" }
          }
        }
      }
    },

    "inferenceResult": {
      "type": "object",
      "description": "Container -> S3 outputs/. Result Lambda đọc file này.",
      "required": ["job_id", "status"],
      "properties": {
        "job_id":         { "type": "string", "format": "uuid" },
        "status":         { "type": "string", "enum": ["completed", "failed"] },
        "raw_output":     { "type": ["string", "null"] },
        "parsed_answer":  { "type": ["string", "null"] },
        "parse_status":   { "type": "string", "enum": ["ok", "recovered", "unparseable"] },
        "error_code":     { "$ref": "#/$defs/errorCode" },
        "error_message":  { "type": ["string", "null"] },
        "model_version":  { "type": "string" },
        "prompt_version": { "type": "string" },
        "parser_version": { "type": "string" },
        "engine_config":  { "type": "object" },
        "generation_config": { "type": "object" },
        "prompt_tokens":  { "type": ["integer", "null"] },
        "output_tokens":  { "type": ["integer", "null"] },
        "finish_reason":  { "type": ["string", "null"] },
        "timings_ms": {
          "type": "object",
          "properties": {
            "image_download": { "type": "number" },
            "prompt_build":   { "type": "number" },
            "inference":      { "type": "number" },
            "total":          { "type": "number" }
          }
        },
        "resources": {
          "type": "object",
          "properties": {
            "vram_peak_mb": { "type": ["number", "null"] },
            "container_id": { "type": ["string", "null"] }
          }
        }
      }
    },

    "snsNotification": {
      "type": "object",
      "description": "Do SageMaker sinh ra, KHÔNG phải ta định nghĩa. Chép ở đây để result-handler có thể validate. inferenceId chính là job_id ta truyền vào invoke_endpoint_async.",
      "required": ["invocationStatus", "inferenceId"],
      "properties": {
        "awsRegion":        { "type": "string" },
        "eventTime":        { "type": "string" },
        "receivedTime":     { "type": "string" },
        "invocationStatus": { "type": "string", "enum": ["Completed", "Failed"] },
        "inferenceId":      { "type": "string" },
        "requestParameters": {
          "type": "object",
          "properties": {
            "contentType":   { "type": "string" },
            "endpointName":  { "type": "string" },
            "inputLocation": { "type": "string" }
          }
        },
        "responseParameters": {
          "type": "object",
          "properties": {
            "contentType":    { "type": "string" },
            "outputLocation": { "type": "string" }
          }
        },
        "failureReason": { "type": "string" },
        "eventSource":   { "type": "string" },
        "eventName":     { "type": "string" }
      }
    }
  },

  "properties": {
    "stateMachine": {
      "description": "Chỉ để tra cứu. Ràng buộc thật nằm ở DB constraint (Sprint 2).",
      "const": {
        "pending":    ["submitted", "failed"],
        "submitted":  ["processing", "completed", "failed"],
        "processing": ["completed", "failed"],
        "completed":  [],
        "failed":     []
      }
    },
    "idempotency": {
      "const": {
        "key_formula": "sha256(image_sha256 + '|' + question + '|' + question_type + '|' + json(choices) + '|' + prompt_version + '|' + model_version)",
        "rationale": "Đổi prompt hay model = phép tính khác = phải cho ra job mới. Nếu chỉ hash ảnh + câu hỏi, sau khi bump PROMPT_VERSION sẽ trả về kết quả cũ sai."
      }
    }
  }
}
```

**File: `finchart/contract.py`** — một nguồn sự thật cho công thức idempotency, cả Lambda và test đều gọi.

> Chỉ import stdlib + `config.py` + `types.py`. Đừng bao giờ để file này chạm vào PIL/torch/vLLM — Sprint 2 sẽ đóng gói nó vào Lambda layer, ở đó chỉ có stdlib.

```python
"""Bám sát schemas/inference-contract.json. Sửa file kia thì phải sửa file này."""
from __future__ import annotations

import hashlib
import json

from finchart.config import MODEL_VERSION, PROMPT_VERSION
from finchart.types import QuestionType

TERMINAL_STATES = frozenset({"completed", "failed"})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"submitted", "failed"}),
    "submitted": frozenset({"processing", "completed", "failed"}),
    "processing": frozenset({"completed", "failed"}),
    "completed": frozenset(),
    "failed": frozenset(),
}


def idempotency_key(image_sha256: str, question: str, question_type: QuestionType,
                    choices: list[str] | None,
                    prompt_version: str = PROMPT_VERSION,
                    model_version: str = MODEL_VERSION) -> str:
    """Cùng ảnh + cùng câu hỏi + cùng prompt + cùng model = cùng phép tính = một job.

    prompt_version và model_version NẰM TRONG key một cách có chủ ý: sau khi bump
    PROMPT_VERSION, cùng câu hỏi phải sinh job mới chứ không trả về kết quả cũ.
    """
    payload = "|".join([
        image_sha256,
        question.strip(),
        question_type,
        json.dumps(choices or [], sort_keys=True, ensure_ascii=False),
        prompt_version,
        model_version,
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())
```

**File: `tests/unit/test_contract.py`**

```python
from finchart.contract import can_transition, idempotency_key


def test_idempotency_ổn_định():
    a = idempotency_key("a" * 64, "What is revenue?", "qa", None)
    b = idempotency_key("a" * 64, "  What is revenue?  ", "qa", None)   # trim
    assert a == b


def test_prompt_version_đổi_thì_key_đổi():
    a = idempotency_key("a" * 64, "Q", "qa", None, prompt_version="v1")
    b = idempotency_key("a" * 64, "Q", "qa", None, prompt_version="v2")
    assert a != b


def test_ảnh_khác_thì_key_khác():
    assert idempotency_key("a" * 64, "Q", "qa", None) != idempotency_key("b" * 64, "Q", "qa", None)


def test_terminal_state_không_đổi_được():
    assert not can_transition("completed", "processing")
    assert not can_transition("failed", "completed")
    assert can_transition("pending", "submitted")
    assert can_transition("submitted", "failed")
```

---

## 9. Cổng Go/No-Go cuối Sprint 1

Chạy checklist này vào cuối tuần 2. Đừng bước sang Sprint 2 nếu cột "Go" chưa xanh hết.

| # | Điều kiện | Ngưỡng | Trạng thái |
|---|---|---|---|
| 1 | Model chạy trên eval subset | ≥ 200 sample | ☐ |
| 2 | Job completion rate | ≥ 0.95 | ☐ |
| 3 | Strict parse rate | ≥ 0.85 | ☐ |
| 4 | Có accuracy theo từng nhóm câu hỏi | có | ☐ |
| 5 | Prompt tokens p95 | < 6000 (còn chỗ cho output trong 8192) | ☐ |
| 6 | VRAM peak | < 22GB (còn biên trên A10G 24GB) | ☐ |
| 7 | `pytest tests/unit` | xanh | ☐ |
| 8 | Notebook không chứa logic (chỉ gọi `finchart/`) | đúng | ☐ |
| 9 | Service quota GPU SageMaker | ≥ 1, **đã được duyệt** | ☐ |
| 10 | Chốt được đúng một model cho Sprint 2–3 | đúng | ☐ |
| 11 | 7 artifact S1-A1..A7 tồn tại | đủ | ☐ |

**Đọc kết quả:**

- **Go** — tất cả xanh → Sprint 2 build container quanh chính `finchart/engine.py` này.
- **Adjust** — hàng 5 hoặc 6 đỏ → hạ `max_pixels` một nấc, chạy lại T4. Vẫn đỏ → chuyển `Qwen2.5-VL-3B`. Cập nhật `config.py` + `model-feasibility.md`, các sprint sau không đổi gì.
- **Adjust** — hàng 3 đỏ → lỗi prompt, không phải lỗi model. Sửa `build_instruction`, bump `PROMPT_VERSION`, chạy lại T4.
- **No-Go** — hàng 9 đỏ và AWS từ chối quota → chuyển sang phương án inference API nếu chương trình cho phép, hoặc đổi region. **Phát hiện việc này ở tuần 1, không phải tuần 3.**

---

## 10. Lịch 2 tuần

| Ngày | Việc | Ra cái gì |
|---|---|---|
| 1 | T1 setup + **request quota GPU ngay** | môi trường chạy được |
| 2–3 | T2 EDA, khám phá schema | `dataset-schema-mapping.md`, `profile.json` |
| 4 | T2 chốt subset + tính vision token budget | `eval-subset.json`, chốt `max_pixels` |
| 5 | T3 module `finchart/` + unit test | S1-A8, tests xanh |
| 6–7 | T4 chạy baseline lần đầu | predictions thô |
| 8 | T4 xem sample lỗi, sửa prompt, chạy lại | `predictions-baseline.jsonl` |
| 9 | T5 feasibility report | S1-A4 |
| 10 | T6 architecture + ADR | S1-A5, S1-A6 |
| 11 | T7 contract + test | S1-A7 |
| 12 | Cổng Go/No-Go | quyết định |

> Ngày 1 làm hai việc: dựng môi trường **và** request quota GPU. Quota chờ AWS duyệt, không chờ bạn. Đây là dependency dài nhất trong sprint.

---

## 11. Những chỗ dễ mất thời gian nhất

| Triệu chứng | Nguyên nhân thật | Cách xử |
|---|---|---|
| vLLM `CUDA out of memory` lúc load | `gpu_memory_utilization` quá cao, hoặc có process khác giữ VRAM | `nvidia-smi` xem process lạ; hạ xuống 0.85 |
| OOM ở sample thứ ~50, không phải lúc load | Một ảnh độ phân giải cao làm phình vision token | Hạ `max_pixels`. Đây chính là thứ T2 bước 4 dự báo trước |
| `KeyError` trong TYPE_MAP | Dataset có type mà EDA chưa gặp | Dùng `TYPE_MAP.get(v)` và log giá trị lạ, đừng để crash giữa chừng |
| Accuracy = 0 trên tất cả | Ground truth map sai cột | In 5 cặp (raw_output, ground_truth) và nhìn bằng mắt |
| TF accuracy ≈ 50% | Ground truth là `0`/`1` chứ không phải `True`/`False` | Sửa map trong `is_correct`, hoặc chuẩn hóa lúc load |
| Notebook chạy được, `import finchart` fail | Thiếu `sys.path.insert(0, "..")` hoặc chưa `pip install -e .` | Thêm dòng path ở cell đầu |
| Baseline chạy 3 tiếng | Đang chạy full dataset chứ không phải subset | Kiểm tra filter `if sample_id not in wanted` |

---

## 12. Sprint 2 cần gì từ Sprint 1

Hết Sprint 1, các giá trị dưới đây phải **có số cụ thể**, không được để trống. Sprint 2 điền thẳng chúng vào Terraform và Dockerfile:

| Giá trị | Lấy từ | Dùng vào |
|---|---|---|
| `engine.load_seconds` | T4 | `container_startup_health_check_timeout_in_seconds` (nhân 3 rồi cộng thời gian tải model từ S3) |
| `max_pixels` | T2 bước 4 | `finchart/config.py` → container |
| VRAM peak | T4 | Xác nhận `ml.g5.2xlarge` là đủ |
| vLLM + transformers version | T1 | Pin cứng trong Dockerfile |
| Model revision hash | T5 | `aws s3 sync` model lên S3 |
| Latency p95 | T4 | `InvocationTimeoutSeconds` (nhân 3) |
| Kích thước model trên đĩa | `du -sh ~/.cache/huggingface` | `model_data_download_timeout_in_seconds`, `volume_size_in_gb` |

> Ghi bảy giá trị này vào cuối `docs/model-feasibility.md` dưới tiêu đề **"Sprint 2 inputs"**. Ngày đầu Sprint 2 bạn sẽ cần đúng chúng.
