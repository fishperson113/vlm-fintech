import json

import pytest

from finchart.dataset import (LABEL_TO_QUESTION_TYPE, Sample, filter_to_subset,
                              load_eval_subset, load_samples, sample_from_dict)


def _row(sample_id="TF-abc_q1", **kw):
    row = {
        "sample_id": sample_id,
        "chart_id": "abc",
        "question": "Revenue grew?",
        "question_type": "true_false",
        "choices": None,
        "ground_truth": "true",
    }
    row.update(kw)
    return row


def test_sample_from_dict_bo_qua_key_la():
    """samples.jsonl còn có pixels/question_len/label — chỉ dùng cho EDA, không vào Sample."""
    s = sample_from_dict(_row(pixels=123456, question_len=13, label="TF_images", row_idx=7))
    assert s.sample_id == "TF-abc_q1"
    assert s.row_idx == 7
    assert not hasattr(s, "pixels")


def test_image_sha256_optional():
    """Khác guide §3.1 (ở đó bắt buộc): EDA không tính sha256 cho cả 7.019 dòng vì phải
    re-encode PNG, quá chậm. chart_id đã lấy từ tên file."""
    assert sample_from_dict(_row()).image_sha256 is None


def test_sample_to_dict_round_trip():
    s = sample_from_dict(_row(row_idx=3))
    assert sample_from_dict(s.to_dict()) == s


def test_label_map_khop_thu_muc_that():
    """Nhãn là TÊN thư mục, không phải index. HuggingFace sort alphabet nên label 0 = MC_images,
    KHÔNG phải TF. Map theo index là bug -> TF accuracy ~50% và bạn đổ lỗi oan cho model."""
    assert LABEL_TO_QUESTION_TYPE == {
        "TF_images": "true_false",
        "MC_images": "multiple_choice",
        "QA_images": "qa",
    }


def test_load_samples(tmp_path):
    p = tmp_path / "samples.jsonl"
    p.write_text(
        json.dumps(_row("TF-a_q1", pixels=1)) + "\n"
        + json.dumps(_row("MC-a_q1", question_type="multiple_choice",
                          choices=["w", "x", "y", "z"], ground_truth="C")) + "\n"
        + "\n",                                  # dòng trống phải bị bỏ qua
        encoding="utf-8",
    )
    samples = load_samples(p)
    assert len(samples) == 2
    assert samples[1].choices == ["w", "x", "y", "z"]
    assert samples[1].question_type == "multiple_choice"


def test_filter_to_subset_giu_thu_tu_cua_file(tmp_path):
    """Giữ đúng thứ tự trong eval-subset.json để chạy lại tất định."""
    samples = [sample_from_dict(_row(f"TF-{i}")) for i in range(5)]
    subset = {"sample_ids": ["TF-3", "TF-0", "TF-4"]}
    out = filter_to_subset(samples, subset)
    assert [s.sample_id for s in out] == ["TF-3", "TF-0", "TF-4"]


def test_filter_to_subset_no_khi_hai_file_lech():
    samples = [sample_from_dict(_row("TF-0"))]
    with pytest.raises(KeyError, match="không có trong samples.jsonl"):
        filter_to_subset(samples, {"sample_ids": ["TF-0", "TF-999"]})


def test_load_eval_subset(tmp_path):
    p = tmp_path / "eval-subset.json"
    p.write_text(json.dumps({"seed": 42, "sample_ids": ["TF-0"]}), encoding="utf-8")
    subset = load_eval_subset(p)
    assert subset["seed"] == 42


def test_import_khong_keo_theo_PIL():
    """types/config/parser/metrics/contract phải chạy được trong Lambda runtime trần.

    finchart/__init__.py cố ý rỗng. Nếu ai đó thêm `from finchart.engine import VLMEngine`
    vào đó, test này sẽ đỏ — và Lambda layer ở Sprint 2 sẽ vỡ vì bị kéo theo PIL/torch/vLLM.
    """
    import subprocess
    import sys

    code = (
        "import sys;"
        "sys.modules['PIL'] = None;"        # giả lập môi trường KHÔNG có PIL
        "import finchart, finchart.types, finchart.config, finchart.parser, finchart.metrics;"
        "print('ok')"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, f"module lõi bị kéo theo PIL:\n{r.stderr}"
