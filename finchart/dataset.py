"""Loading và chuẩn hóa FinChart-Bench về schema nội bộ của dự án.

PIL được import LAZY (trong image_sha256) để module này còn dùng được ở nơi
chỉ cần đọc samples.jsonl mà không cần xử lý ảnh.
"""
from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass, asdict, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any

from finchart.types import QuestionType

if TYPE_CHECKING:
    from PIL import Image

HF_DATASET_ID = "Tizzzzy/FinChart-Bench"
HF_DATASET_REVISION = "d3cea12aa1c5ccc5b5a891d28ce2a165a7ee45ff"   # chốt ở T2, pin cứng ở S2

# Câu hỏi KHÔNG nằm trong dataset. load_dataset() trả imagefolder chỉ có image+label.
# Chi tiết join: docs/dataset-schema-mapping.md
ANNOTATION_FILES = {
    "TF_images": "TF_data.json",
    "MC_images": "MC_data.json",
    "QA_images": "QA_data.json",
}

LABEL_TO_QUESTION_TYPE: dict[str, QuestionType] = {
    "TF_images": "true_false",
    "MC_images": "multiple_choice",
    "QA_images": "qa",
}


@dataclass(frozen=True)
class Sample:
    """Một đơn vị công việc. Đây là schema nội bộ — mọi thứ downstream chỉ biết đến nó."""

    sample_id: str
    chart_id: str        # nhóm các sample cùng một biểu đồ
    question: str
    question_type: QuestionType
    choices: list[str] | None
    ground_truth: str

    # Metadata từ EDA (data/samples.jsonl). Không bắt buộc: ở Sprint 2 job đến từ Lambda
    # với ảnh do người dùng upload, không có mấy field này.
    image_file: str | None = None
    row_idx: int | None = None       # index vào dataset arrow -> train_data[row_idx]["image"]
    chart_type: str | None = None
    width: int | None = None
    height: int | None = None

    # CỐ Ý optional, khác guide §3.1 (ở đó là bắt buộc). image_sha256() phải re-encode PNG,
    # quá chậm để chạy cho cả 7.019 dòng ở EDA. chart_id đã lấy từ tên file nên EDA không cần.
    # T4 tính cho 305 sample của eval subset khi ghi predictions.
    image_sha256: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def image_sha256(img: "Image.Image") -> str:
    """Hash nội dung ảnh đã chuẩn hóa. Ổn định giữa các lần chạy và giữa local/cloud.

    Hash trên PNG bytes đã re-encode chứ không phải file gốc, để cùng một biểu đồ
    lưu ở JPEG và PNG vẫn ra cùng hash.
    """
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return hashlib.sha256(buf.getvalue()).hexdigest()


_SAMPLE_FIELDS = {f.name for f in fields(Sample)}


def sample_from_dict(row: dict[str, Any]) -> Sample:
    """Bỏ qua key lạ. samples.jsonl còn có pixels/question_len/label — chỉ dùng cho EDA."""
    return Sample(**{k: v for k, v in row.items() if k in _SAMPLE_FIELDS})


def load_samples(path: str | Path) -> list[Sample]:
    """Đọc data/samples.jsonl — kết quả join đã hoàn chỉnh, sinh bởi notebook 01.

    Notebook 02 PHẢI dùng hàm này chứ không join lại. Join hai lần = hai kết quả có thể
    lệch nhau = baseline vô nghĩa. Join thật nằm ở notebook 01 (Bước 3), đã kiểm chứng
    7.019/7.019 và soi tay ở Bước 7.
    """
    path = Path(path)
    return [sample_from_dict(json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_eval_subset(path: str | Path) -> dict:
    """Đọc data/eval-subset.json. Subset ĐÓNG BĂNG cho cả 3 sprint — Sprint 3 chạy lại y hệt."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def filter_to_subset(samples: list[Sample], subset: dict) -> list[Sample]:
    """Lọc theo sample_ids của eval subset, giữ đúng thứ tự trong file để chạy lại tất định."""
    by_id = {s.sample_id: s for s in samples}
    missing = [sid for sid in subset["sample_ids"] if sid not in by_id]
    if missing:
        raise KeyError(
            f"{len(missing)} sample_id trong eval-subset.json không có trong samples.jsonl "
            f"(vd {missing[:3]}). Hai file lệch nhau -> chạy lại notebook 01."
        )
    return [by_id[sid] for sid in subset["sample_ids"]]
