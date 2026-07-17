"""Chấm điểm. Quy tắc so sánh QA là một QUYẾT ĐỊNH, phải ghi vào báo cáo.

Chỉ stdlib.
"""
from __future__ import annotations

from collections import defaultdict

from finchart.parser import to_number
from finchart.types import QuestionType

QA_RELATIVE_TOLERANCE = 0.05   # 5%. Ghi con số này vào functional-benchmark.md.

# Mốc đoán bừa, đo từ FinChart-Bench ở T2 (data/profile.json -> majority_baseline).
# KHÔNG phải hằng số phổ quát — nó là thuộc tính của dataset này.
# Dùng để đọc accuracy: model không vượt rõ mốc này thì nó không đọc biểu đồ.
MAJORITY_BASELINE = {
    "multiple_choice": 0.416,   # luôn trả "C" (978/2350)
    "true_false": 0.504,        # luôn trả "true" (1201/2384)
    "qa": 0.0,                  # số thực không chặn -> không đoán bừa được
}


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
    report = {
        "n": n,
        "overall_accuracy": n_correct / n if n else 0.0,
        "by_question_type": {
            qt: {
                "n": v["n"],
                "accuracy": v["correct"] / v["n"] if v["n"] else 0.0,
                "majority_baseline": MAJORITY_BASELINE.get(qt),
                # Con số THẬT cần đọc. <= 0 nghĩa là model không hơn gì việc đoán bừa.
                "lift_over_majority": (
                    (v["correct"] / v["n"]) - MAJORITY_BASELINE[qt]
                    if v["n"] and qt in MAJORITY_BASELINE else None
                ),
            }
            for qt, v in sorted(by_type.items())
        },
        "parse_status": dict(parse_status),
        "parse_success_rate": (
            (parse_status["ok"] + parse_status["recovered"]) / n if n else 0.0
        ),
        "strict_parse_rate": parse_status["ok"] / n if n else 0.0,
        "qa_relative_tolerance": QA_RELATIVE_TOLERANCE,
    }
    return report


def answer_distribution(predictions: list[dict], question_type: QuestionType) -> dict:
    """Phân bố đáp án model TRẢ RA (khác với phân bố ground truth).

    Vì sao cần: accuracy vượt mốc đa số vẫn CHƯA đủ để kết luận model đọc biểu đồ.
    Ví dụ model đọc được 40% chart, còn lại bấm bừa "C": nó ăn 40 + 0.6*0.416 ~= 65%,
    nhìn như +23 điểm so với mốc 41,6% — nhưng thực chất chỉ đọc được 40%.
    Bằng chứng nằm ở chỗ nó trả "C" tới ~77% số lần trong khi ground truth chỉ có 41,6%.

    So dist này với profile.json -> majority_baseline.<type>.distribution.
    Lệch nhiều = model đang bấm theo quán tính, không phải đang đọc.
    """
    counts: dict[str, int] = defaultdict(int)
    total = 0
    for p in predictions:
        if p["question_type"] != question_type:
            continue
        total += 1
        counts[str(p["parsed_answer"])] += 1
    return {
        "n": total,
        "counts": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
        "share": {k: v / total for k, v in sorted(counts.items(), key=lambda kv: -kv[1])} if total else {},
    }


def qa_tolerance_sweep(predictions: list[dict],
                       tolerances: tuple[float, ...] = (0.01, 0.02, 0.05, 0.10, 0.20)) -> dict:
    """QA accuracy ở nhiều mức dung sai. Dùng để CHỌN tolerance bằng số liệu.

    T2 phát hiện 159/2285 đáp án QA có abs(x) < 1 và 5 đáp án bằng 0 — với chúng, dung sai
    tương đối 5% rất chặt (truth 0.42 -> chỉ chấp nhận +-0.021). Guide §5.2 cảnh báo:
    "QA accuracy rất thấp nhưng raw output nhìn hợp lý = lỗi so sánh, không phải lỗi model".
    Hàm này cho biết đó là lỗi so sánh hay không: nếu accuracy nhảy vọt khi nới dung sai,
    model đọc đúng chart và ta đang chấm quá chặt. Nếu đường cong phẳng, model sai thật.
    """
    qa = [p for p in predictions if p["question_type"] == "qa"]
    out: dict[str, float] = {}
    for tol in tolerances:
        n_ok = 0
        for p in qa:
            pred, truth = to_number(p["parsed_answer"]), to_number(p["ground_truth"])
            if pred is None or truth is None:
                continue
            if truth == 0:
                n_ok += abs(pred) < 1e-9
            elif abs(pred - truth) / abs(truth) <= tol:
                n_ok += 1
        out[f"tol_{tol:g}"] = n_ok / len(qa) if qa else 0.0
    return {"n": len(qa), "accuracy_by_tolerance": out}
