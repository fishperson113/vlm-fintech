from finchart.metrics import (MAJORITY_BASELINE, answer_distribution, is_correct,
                              qa_tolerance_sweep, score)


def _pred(sample_id, qtype, correct, parse_status="ok", parsed=None, truth=None):
    return {
        "sample_id": sample_id,
        "question_type": qtype,
        "correct": correct,
        "parse_status": parse_status,
        "parsed_answer": parsed,
        "ground_truth": truth,
    }


def test_is_correct_true_false_khong_phan_biet_hoa_thuong():
    """Ta hạ ground truth về 'true'/'false' lúc join, nhưng model trả 'True'.

    Guide §11: 'TF accuracy ~= 50%' thường là lỗi map hoa/thường chứ không phải model dốt.
    """
    assert is_correct("true", "true", "true_false")
    assert is_correct("True", "true", "true_false")
    assert not is_correct("false", "true", "true_false")


def test_is_correct_multiple_choice():
    assert is_correct("C", "C", "multiple_choice")
    assert is_correct("c", "C", "multiple_choice")
    assert not is_correct("B", "C", "multiple_choice")


def test_is_correct_pred_none():
    assert not is_correct(None, "true", "true_false")
    assert not is_correct(None, "140", "qa")


def test_score_rong():
    r = score([])
    assert r["n"] == 0
    assert r["overall_accuracy"] == 0.0
    assert r["strict_parse_rate"] == 0.0


def test_score_tach_theo_nhom():
    preds = [
        _pred("1", "true_false", True),
        _pred("2", "true_false", False),
        _pred("3", "multiple_choice", True),
        _pred("4", "qa", True, parse_status="recovered"),
    ]
    r = score(preds)
    assert r["n"] == 4
    assert r["overall_accuracy"] == 0.75
    assert r["by_question_type"]["true_false"]["accuracy"] == 0.5
    assert r["by_question_type"]["true_false"]["n"] == 2
    assert r["strict_parse_rate"] == 0.75      # 3/4 "ok"
    assert r["parse_success_rate"] == 1.0      # ok + recovered


def test_score_bao_lift_so_voi_moc_doan_bua():
    """Cổng Go/No-Go của guide §9 KHÔNG có mốc này -> pass được bằng model chỉ biết bấm 'C'.
    lift <= 0 nghĩa là model không hơn gì đoán bừa."""
    preds = [_pred(str(i), "multiple_choice", i < 42) for i in range(100)]   # accuracy 0.42
    r = score(preds)
    mc = r["by_question_type"]["multiple_choice"]
    assert mc["accuracy"] == 0.42
    assert mc["majority_baseline"] == MAJORITY_BASELINE["multiple_choice"]
    assert abs(mc["lift_over_majority"] - 0.004) < 1e-9      # ~ bằng đoán bừa


def test_answer_distribution_bat_duoc_thien_kien_vi_tri():
    """Model bấm 'C' 8/10 lần trong khi ground truth chỉ có C 41,6% -> đang bấm theo quán tính."""
    preds = [_pred(str(i), "multiple_choice", False, parsed="C") for i in range(8)]
    preds += [_pred("8", "multiple_choice", False, parsed="A")]
    preds += [_pred("9", "true_false", False, parsed="true")]      # nhóm khác, phải bị lọc ra

    dist = answer_distribution(preds, "multiple_choice")
    assert dist["n"] == 9
    assert dist["counts"]["C"] == 8
    assert abs(dist["share"]["C"] - 8 / 9) < 1e-9
    assert "true" not in dist["counts"]


def test_qa_tolerance_sweep():
    """Đường cong dốc = ta đang chấm quá chặt. Phẳng = model sai thật. (Guide §5.2)"""
    preds = [
        _pred("1", "qa", False, parsed="100", truth="100"),      # lệch 0%
        _pred("2", "qa", False, parsed="103", truth="100"),      # lệch 3%
        _pred("3", "qa", False, parsed="108", truth="100"),      # lệch 8%
        _pred("4", "qa", False, parsed="500", truth="100"),      # lệch 400%
        _pred("5", "true_false", True, parsed="true", truth="true"),   # phải bị lọc ra
    ]
    r = qa_tolerance_sweep(preds, tolerances=(0.01, 0.05, 0.10))
    assert r["n"] == 4
    assert r["accuracy_by_tolerance"]["tol_0.01"] == 0.25    # chỉ sample 1
    assert r["accuracy_by_tolerance"]["tol_0.05"] == 0.5     # sample 1, 2
    assert r["accuracy_by_tolerance"]["tol_0.1"] == 0.75     # sample 1, 2, 3


def test_qa_tolerance_sweep_truth_bang_0():
    preds = [
        _pred("1", "qa", False, parsed="0", truth="0"),
        _pred("2", "qa", False, parsed="1", truth="0"),
    ]
    r = qa_tolerance_sweep(preds, tolerances=(0.05,))
    assert r["accuracy_by_tolerance"]["tol_0.05"] == 0.5
