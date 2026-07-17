"""Xây dựng multimodal prompt. Bump PROMPT_VERSION trong config.py khi sửa file này.

Định dạng ép ở đây PHẢI khớp chính xác regex trong parser.py. Hai file này là một cặp;
sửa một cái mà quên cái kia thì parse rate tụt và bạn sẽ đi đổ lỗi cho model.
"""
from __future__ import annotations

from finchart.types import QuestionType

SYSTEM_PROMPT = (
    "You are a precise financial chart analyst. "
    "You read the chart carefully and answer using only what the chart shows. "
    "You always follow the requested answer format exactly, with no explanation."
)


def build_instruction(question: str, question_type: QuestionType,
                      choices: list[str] | None = None) -> str:
    """Ràng buộc định dạng đầu ra. Đây là thứ giữ cho parse success rate cao."""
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
        # SAI LỆCH CÓ CHỦ Ý so với guide §4.2.
        #
        # Guide ép "Respond with only the value, INCLUDING ITS UNIT or sign if shown
        # on the chart". Trên FinChart-Bench điều đó làm hỏng việc chấm điểm.
        #
        # Ground truth của QA là SỐ TRẦN, đơn vị nằm trong CÂU HỎI:
        #     question: "What is the difference in gross profit ($M) between 1Q11 and 1Q15?"
        #     answer:   140            <- không phải 140000000
        #
        # Theo guide, model sẽ trả "140 million". parser.to_number() thấy chữ "million"
        # nên nhân 1e6 -> 1.4e8, đem so với truth 140 -> SAI, dù model đọc chart hoàn toàn đúng.
        # Đây là kiểu hỏng tệ nhất: không exception, parse_status vẫn "ok", chỉ là số sai.
        #
        # Dải giá trị thật: -792 .. 4.2e9, median 31, 54 số âm, 5 số bằng 0, 159 số |x|<1.
        # Không có đơn vị chung -> tuyệt đối không được chuẩn hóa scale. Ép số trần.
        # Xem data/profile.json -> qa_ground_truth.
        return (
            f"{question}\n\n"
            "Respond with only a number, in the same unit and scale the question asks for.\n"
            "Do not write any unit, currency symbol, percent sign, or thousands separator.\n"
            "Do not write words such as 'million' or 'billion' — write the plain number only.\n"
            "Use a leading minus sign for a negative value.\n"
            "Valid answers look like: 140    -3.5    0.42    4200000000\n"
            "Do not write a sentence. Do not explain."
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
