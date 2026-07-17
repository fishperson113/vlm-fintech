"""Cấu hình được version hóa. Mọi thay đổi ở đây PHẢI kèm bump version tương ứng.

Chỉ stdlib — Lambda ở Sprint 2 import file này để lấy PROMPT_VERSION/MODEL_VERSION
cho công thức idempotency key.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

MODEL_ID = "Qwen/Qwen2.5-VL-7B-Instruct"


def model_version_from_id(model_id: str) -> str:
    """'Qwen/Qwen2.5-VL-7B-Instruct' -> 'qwen2.5-vl-7b-instruct'

    Suy ra chứ KHÔNG hardcode. Trước đây MODEL_VERSION là hằng số module, nên
    EngineConfig(model="...-3B-Instruct") vẫn ghi model_version="...-7b-instruct"
    vào record — hai field trong cùng một dòng mâu thuẫn nhau. Nguy hiểm hơn:
    model_version đi vào idempotency key ở Sprint 2, nên hai model khác nhau sẽ
    sinh cùng một key và job của model này trả về kết quả của model kia.
    """
    return model_id.rstrip("/").split("/")[-1].lower()


MODEL_VERSION = model_version_from_id(MODEL_ID)   # "qwen2.5-vl-7b-instruct"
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

    @property
    def model_version(self) -> str:
        """Định danh model cho record và idempotency key.

        Luôn dùng cái này thay cho hằng số MODEL_VERSION khi đã có một EngineConfig trong tay —
        MODEL_VERSION chỉ là mặc định của 7B, nó KHÔNG biết bạn đang chạy model nào.
        """
        return model_version_from_id(self.model)

    @property
    def run_key(self) -> str:
        """Partition key cho tên file predictions. Gồm CẢ dtype, không chỉ model.

        Vì sao: fp16 và bf16 cho ra kết quả KHÁC NHAU trên cùng một model. Chúng khác dải
        mũ/định trị, và với greedy decoding (temperature=0) một sai khác nhỏ đủ lật một token
        → đổi đáp án. Hai lần chạy đó KHÔNG được ghi chung file.

        Ca có thật: Colab cấp Tesla T4 (compute 7.5) → không có bf16 → buộc phải fp16.
        Hôm sau được L4/A100 → chạy bf16. Nếu tên file chỉ có model_version, lần chạy thứ hai
        sẽ thấy 305 dòng cũ và bỏ qua sạch.
        """
        return f"{self.model_version}-{self.dtype}"

    def to_dict(self) -> dict:
        """CỐ Ý không kèm model_version: giữ round-trip EngineConfig(**cfg.to_dict()).

        Record ở T4 ghi model_version thành field riêng, lấy từ `cfg.model_version`.
        """
        return asdict(self)


DEFAULT_GENERATION = GenerationConfig()
DEFAULT_ENGINE = EngineConfig()

# Fallback đã chốt sẵn ở guide §1, dùng khi 7B không vừa VRAM.
# EngineConfig(model=...) là toàn bộ thứ cần để đổi model — mọi chỗ khác suy ra từ đây.
ENGINE_3B = EngineConfig(model="Qwen/Qwen2.5-VL-3B-Instruct")

# --- Ràng buộc phần cứng: bfloat16 cần compute capability >= 8.0 (Ampere trở lên) ---
#
#   Tesla T4    7.5  Turing  -> KHÔNG có bf16   (Colab free hay cấp con này)
#   A10G        8.6  Ampere  -> có bf16         (ml.g5.2xlarge — đích deploy)
#   L4          8.9  Ada     -> có bf16
#   A100        8.0  Ampere  -> có bf16
#
# Guide §1 chốt bf16 vì "A10G hỗ trợ native". Trên T4, vLLM sẽ nổ:
#   ValueError: Bfloat16 is only supported on GPUs with compute capability of at least 8.0
#
# CẢNH BÁO: fp16 chỉ để DỰNG PIPELINE, không phải baseline chính thức.
# Sprint 3 so "local vs cloud"; nếu baseline là fp16-T4 còn cloud là bf16-A10G thì khác biệt
# đến từ pipeline hay từ độ chính xác số học — không phân biệt được, và phép so mất giá trị.
# Baseline của record PHẢI là bf16, chạy trên Ampere+ (Colab L4/A100 hoặc EC2 g5.2xlarge).
# Guide §2.1: "Mục tiêu Sprint 1 là pipeline đúng, số liệu có thể lấy trên cloud sau."
ENGINE_3B_FP16 = EngineConfig(model="Qwen/Qwen2.5-VL-3B-Instruct", dtype="float16")

BF16_MIN_COMPUTE_CAPABILITY = (8, 0)
