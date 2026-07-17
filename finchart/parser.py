"""Parse output thô của model thành đáp án chuẩn hóa.

Chỉ stdlib. Bump PARSER_VERSION trong config.py khi sửa file này.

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
    """n_choices trên FinChart-Bench luôn là 4 (choices là dict A..D), nhưng giữ tổng quát.

    Lưu ý về _LETTER_LOOSE: nó lấy chữ cái ĐẦU TIÊN bắt gặp, nên với output kiểu
    "A is wrong, the answer is C" nó trả "A". Chấp nhận được vì (1) prompt ép một chữ cái,
    (2) mọi ca như vậy bị đánh dấu "recovered" và cổng Go/No-Go đòi strict_parse_rate >= 0.85,
    (3) T4 §5.1 bắt buộc soi tay các sample parse hỏng. Nếu số liệu T4 cho thấy ca này
    nhiều, sửa ở đây và bump PARSER_VERSION.
    """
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


def to_number(s: str | None) -> float | None:
    """'$1.2 billion' -> 1.2e9 ; '(3.5)' -> -3.5 (dấu ngoặc kế toán) ; '45%' -> 45.0

    CẢNH BÁO — tương tác với prompts.build_instruction():
    hàm này nhân theo từ khóa scale ('million', 'billion'...). Ground truth QA của
    FinChart-Bench là SỐ TRẦN với đơn vị nằm trong câu hỏi, nên nếu model trả
    "140 million" cho truth 140, hàm này ra 1.4e8 và bạn chấm sai một câu đúng.
    Prompt QA vì vậy PHẢI cấm từ khóa đơn vị. Đừng bỏ scale ở đây — nó vẫn cần cho
    ảnh/câu hỏi tự do ở Sprint 2, nơi người dùng thật có thể hỏi bất kỳ kiểu gì.
    """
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
