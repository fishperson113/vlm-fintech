import pytest

from finchart.prompts import SYSTEM_PROMPT, build_instruction, build_messages


def test_true_false_ep_mot_tu():
    out = build_instruction("Revenue grew in 2015.", "true_false")
    assert "Revenue grew in 2015." in out
    assert "exactly one word" in out
    assert "Do not explain." in out


def test_multiple_choice_render_dung_chu_cai():
    out = build_instruction("Which quarter was highest?", "multiple_choice",
                            ["1Q11", "1Q12", "1Q14", "1Q15"])
    assert "A. 1Q11" in out
    assert "D. 1Q15" in out
    assert "exactly one letter from A, B, C, D" in out


def test_multiple_choice_khong_co_choices_thi_no():
    with pytest.raises(ValueError):
        build_instruction("Which?", "multiple_choice")
    with pytest.raises(ValueError):
        build_instruction("Which?", "multiple_choice", [])


def test_question_type_la_khong_hop_le():
    with pytest.raises(ValueError):
        build_instruction("Q", "essay")     # type: ignore[arg-type]


# ---------------------------------------------------------------- sai lệch #4 vs guide §4.2

def test_qa_cam_don_vi():
    """Ground truth QA của FinChart-Bench là số trần; đơn vị nằm trong câu hỏi.

    Guide §4.2 ép "including its unit" -> model trả "140 million" -> to_number() nhân 1e6
    -> chấm sai một câu đúng. Prompt phải cấm đơn vị. Xem test_parser.py::
    test_qa_don_vi_pha_hong_ket_qua để thấy hậu quả cụ thể.
    """
    out = build_instruction("What is the difference in gross profit ($M)?", "qa")

    assert "only a number" in out
    # phải cấm rõ ràng các thứ làm to_number() hiểu sai
    for cam in ["unit", "currency symbol", "percent sign", "thousands separator",
                "million", "billion"]:
        assert cam in out, f"prompt QA phải cấm {cam!r}"
    # và KHÔNG được lặp lại câu chữ của guide
    assert "including its unit" not in out


def test_qa_co_vi_du_va_dau_am():
    """T2: 54 đáp án âm, dải -792 .. 4.2e9. Model phải biết viết dấu trừ và số lớn không phân cách."""
    out = build_instruction("What is the change?", "qa")
    assert "minus sign" in out
    assert "-3.5" in out            # ví dụ số âm
    assert "4200000000" in out      # ví dụ số lớn, không dấu phẩy


# ---------------------------------------------------------------- messages

def test_build_messages_co_anh_va_system():
    msgs = build_messages("Q?", "true_false")
    assert msgs[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert msgs[1]["role"] == "user"
    types = [c["type"] for c in msgs[1]["content"]]
    assert types == ["image", "text"], "ảnh phải đứng trước text theo chat format của Qwen"


def test_build_messages_truyen_choices_xuong_instruction():
    msgs = build_messages("Which?", "multiple_choice", ["x", "y"])
    text = msgs[1]["content"][1]["text"]
    assert "A. x" in text and "B. y" in text
    assert "A, B" in text


def test_prompt_on_dinh():
    """Prompt là một phần của hợp đồng: đổi nó thì PHẢI bump PROMPT_VERSION trong config.py,
    nếu không idempotency key cũ sẽ trả về kết quả tính bằng prompt khác."""
    a = build_instruction("Same question", "true_false")
    b = build_instruction("Same question", "true_false")
    assert a == b
