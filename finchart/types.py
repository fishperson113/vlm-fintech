"""Kiểu dùng chung, KHÔNG import gì ngoài stdlib.

Tách riêng có chủ ý: Lambda ở Sprint 2 cần QuestionType nhưng KHÔNG được kéo theo
PIL/torch. Mọi thứ trong file này phải chạy được trong Lambda runtime trần.
"""
from __future__ import annotations

from typing import Literal

QuestionType = Literal["true_false", "multiple_choice", "qa"]
JobStatus = Literal["pending", "submitted", "processing", "completed", "failed"]
ParseStatus = Literal["ok", "recovered", "unparseable"]

QUESTION_TYPES: tuple[QuestionType, ...] = ("true_false", "multiple_choice", "qa")
