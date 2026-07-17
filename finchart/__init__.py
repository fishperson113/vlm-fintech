"""Shared logic cho FinChart VLM inference.

CỐ Ý KHÔNG re-export gì ở đây. Đừng thêm `from finchart.engine import VLMEngine`.

Lý do: Sprint 2 đóng gói `types.py` + `config.py` + `contract.py` vào một Lambda layer
chỉ có stdlib. Nếu `__init__.py` import engine, thì `import finchart.types` sẽ kéo theo
PIL -> torch -> vLLM, và Lambda layer vỡ.

Luôn import thẳng module cần dùng:
    from finchart.types import QuestionType        # stdlib thuần, Lambda dùng được
    from finchart.parser import parse              # stdlib thuần
    from finchart.engine import VLMEngine          # kéo theo PIL; vllm nạp lúc khởi tạo
"""

__version__ = "0.1.0"
