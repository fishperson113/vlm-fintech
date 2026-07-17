import pytest

from finchart.metrics import is_correct
from finchart.parser import parse, parse_multiple_choice, parse_qa, parse_true_false, to_number


@pytest.mark.parametrize("text,expected,status", [
    ("True", "true", "ok"),
    ("false", "false", "ok"),
    ("  TRUE  ", "true", "ok"),
    ("Yes", "true", "ok"),
    ("The statement is true based on the chart.", "true", "recovered"),
    ("It is neither clearly true nor false", None, "unparseable"),
    ("", None, "unparseable"),
])
def test_true_false(text, expected, status):
    assert parse_true_false(text) == (expected, status)


@pytest.mark.parametrize("text,n,expected,status", [
    ("B", 4, "B", "ok"),
    ("(C)", 4, "C", "ok"),
    ("D.", 4, "D", "ok"),
    ("The answer is A", 4, "A", "recovered"),
    ("E", 4, None, "unparseable"),          # ngoài phạm vi lựa chọn
    ("I cannot tell", 4, None, "unparseable"),
])
def test_multiple_choice(text, n, expected, status):
    assert parse_multiple_choice(text, n) == (expected, status)


@pytest.mark.parametrize("text,expected", [
    ("$1.2 billion", 1.2e9),
    ("1,234.5", 1234.5),
    ("45%", 45.0),
    ("(3.5)", -3.5),          # dấu ngoặc kế toán = số âm
    ("-7", -7.0),
    ("120 million", 120e6),
    ("no data", None),
])
def test_to_number(text, expected):
    assert to_number(text) == expected


def test_to_number_none():
    assert to_number(None) is None


def test_qa_numeric_tolerance():
    assert is_correct("1.21 billion", "1.2 billion", "qa")      # trong 5%
    assert not is_correct("1.5 billion", "1.2 billion", "qa")   # ngoài 5%
    assert is_correct("$1,200,000,000", "1.2 billion", "qa")    # khác đơn vị, cùng giá trị


def test_qa_zero_ground_truth():
    assert is_correct("0", "0", "qa")
    assert not is_correct("1", "0", "qa")


# ---------------------------------------------------------------- FinChart-Bench cụ thể

def test_parse_dispatch():
    assert parse("True", "true_false") == ("true", "ok")
    assert parse("C", "multiple_choice", 4) == ("C", "ok")
    assert parse("140", "qa") == ("140", "ok")


@pytest.mark.parametrize("truth", ["140", "2.6", "-792", "4200000000", "0.42"])
def test_qa_ground_truth_thuc_te_parse_duoc(truth):
    """Ground truth QA thật của FinChart-Bench là số trần. to_number() phải đọc được hết."""
    assert to_number(truth) is not None
    assert is_correct(truth, truth, "qa")     # model trả đúng y hệt -> phải đúng


def test_qa_model_tra_so_tran_thi_dung():
    """Định dạng mà prompt QA (đã sửa) ép ra: số trần, không đơn vị."""
    assert is_correct("140", "140", "qa")
    assert is_correct("-3.5", "-3.5", "qa")
    assert is_correct("4200000000", "4200000000", "qa")


def test_qa_don_vi_pha_hong_ket_qua():
    """Đây là LÝ DO prompt QA phải cấm từ khóa đơn vị (sai lệch #4 so với guide §4.2).

    Ground truth 140 nghĩa là "140 triệu" — đơn vị nằm trong câu hỏi ("...($M)...").
    Nếu prompt cho phép model viết đơn vị, nó trả "140 million", to_number() nhân 1e6,
    và một câu ĐÚNG bị chấm SAI. Không có exception, parse_status vẫn "ok".
    """
    assert to_number("140 million") == 140e6
    assert not is_correct("140 million", "140", "qa")   # model đọc đúng chart nhưng bị chấm sai

    # Còn "$140M" thì may mắn thoát, vì \bm\b không khớp trong "140M".
    # Đừng dựa vào may mắn này — prompt vẫn phải cấm đơn vị.
    assert to_number("$140M") == 140.0
    assert is_correct("$140M", "140", "qa")


def test_qa_so_am_va_so_nho():
    """T2 đo được: 54 đáp án âm, 159 đáp án abs(x) < 1, 5 đáp án bằng 0."""
    assert to_number("-792") == -792.0
    assert is_correct("-792", "-792", "qa")

    # Dung sai 5% trên số nhỏ rất chặt: truth 0.42 -> chỉ chấp nhận +-0.021
    assert is_correct("0.43", "0.42", "qa")        # lệch 2,4% -> lọt
    assert not is_correct("0.45", "0.42", "qa")    # lệch 7,1% -> trượt
