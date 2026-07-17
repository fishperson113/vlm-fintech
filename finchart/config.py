"""Cấu hình được version hóa. Mọi thay đổi ở đây PHẢI kèm bump version tương ứng.

Chỉ stdlib — Lambda ở Sprint 2 import file này để lấy PROMPT_VERSION/MODEL_VERSION
cho công thức idempotency key.
"""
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
    """Tham số load vLLM.

    `max_pixels` CHỐT TỪ EDA (T2), không phải mặc định copy từ guide. Xem data/profile.json
    -> vision_token_budget. Đọc như sau: 1280 * 28 * 28 nghĩa là "trần 1280 vision token",
    vì Qwen2.5-VL dùng patch 14px + merger 2x2 -> mỗi token phủ 28x28 px.

    Số đo thật trên FinChart-Bench @ 1280:
      - vision token: p50=835, p95=1280 (đụng trần), max=1280
      - tệ nhất 1280 + ~250 text + 256 output = 1.786 / 8.192  ->  dư 78%
      - 26,2% ảnh bị thu nhỏ

    => max_model_len KHÔNG phải ràng buộc. Ràng buộc thật là VRAM (đo ở T4).
       Nếu phải hạ, hạ xuống 1024 trước: ảnh median (655k px) vẫn không bị đụng tới,
       chỉ cái đuôi ảnh to bị co. Xuống 768 mới bắt đầu cắt vào ảnh median (55,8% ảnh).
    """

    model: str = MODEL_ID
    max_model_len: int = 8192
    gpu_memory_utilization: float = 0.90
    dtype: str = "bfloat16"
    max_pixels: int = 1280 * 28 * 28    # = 1_003_520 — chốt từ T2
    min_pixels: int = 256 * 28 * 28
    limit_images_per_prompt: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


DEFAULT_GENERATION = GenerationConfig()
DEFAULT_ENGINE = EngineConfig()
