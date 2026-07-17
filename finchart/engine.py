"""Wrapper vLLM. Đây CHÍNH XÁC là code sẽ chạy trong container SageMaker ở Sprint 2.

Notebook baseline và container phải cho ra cùng kết quả trên cùng input,
nếu không thì so sánh Sprint 3 vô nghĩa.

vllm/transformers được import BÊN TRONG hàm, không phải ở module level, để
`import finchart.engine` không đòi GPU stack. Nhờ vậy test unit chạy được ở máy không GPU.
"""
from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from finchart.config import DEFAULT_ENGINE, DEFAULT_GENERATION, EngineConfig, GenerationConfig
from finchart.parser import parse
from finchart.prompts import build_messages
from finchart.types import QuestionType

if TYPE_CHECKING:
    from PIL import Image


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
        # GHI LẠI con số này. Nó là input trực tiếp cho Terraform ở Sprint 2:
        # container_startup_health_check_timeout_in_seconds.
        self.load_seconds = time.perf_counter() - t0

    def warmup(self) -> None:
        """Chạy một inference giả để CUDA graph / allocator ổn định trước traffic thật.
        Ở Sprint 2 việc này xảy ra trước khi /ping trả 200."""
        from PIL import Image as PILImage

        dummy = PILImage.new("RGB", (448, 448), color="white")
        self.infer(dummy, "What color is this image?", "qa")

    def infer(self, image: "Image.Image", question: str, question_type: QuestionType,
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
            # finish_reason == "length" nhiều = model viết dài dòng -> SỬA PROMPT,
            # không phải tăng max_tokens.
            "finish_reason": out.outputs[0].finish_reason,
            "timings_ms": {
                "prompt_build": round((t_prompt - t_start) * 1000, 2),
                "inference": round((t_infer - t_prompt) * 1000, 2),
                "total": round((time.perf_counter() - t_start) * 1000, 2),
            },
        }
