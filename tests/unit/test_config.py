import pytest

from finchart.config import (BF16_MIN_COMPUTE_CAPABILITY, DEFAULT_ENGINE, DEFAULT_GENERATION,
                            ENGINE_3B, ENGINE_3B_FP16, MODEL_ID, MODEL_VERSION, EngineConfig,
                            GenerationConfig, model_version_from_id)


@pytest.mark.parametrize("model_id,expected", [
    ("Qwen/Qwen2.5-VL-7B-Instruct", "qwen2.5-vl-7b-instruct"),
    ("Qwen/Qwen2.5-VL-3B-Instruct", "qwen2.5-vl-3b-instruct"),
    ("Qwen/Qwen2.5-VL-7B-Instruct-AWQ", "qwen2.5-vl-7b-instruct-awq"),
    ("Qwen2.5-VL-3B-Instruct", "qwen2.5-vl-3b-instruct"),     # không có org
])
def test_model_version_from_id(model_id, expected):
    assert model_version_from_id(model_id) == expected


def test_model_version_giu_nguyen_gia_tri_cu():
    """Đổi từ hằng số hardcode sang suy ra — giá trị phải KHÔNG đổi, nếu không thì
    idempotency key ở Sprint 2 đổi theo và mọi job cũ bị tính lại."""
    assert MODEL_VERSION == "qwen2.5-vl-7b-instruct"
    assert MODEL_VERSION == model_version_from_id(MODEL_ID)


def test_engine_config_model_version_bam_theo_model():
    """Bug đa-model: trước đây đổi model nhưng model_version vẫn trả về của 7B."""
    assert DEFAULT_ENGINE.model_version == "qwen2.5-vl-7b-instruct"
    assert ENGINE_3B.model_version == "qwen2.5-vl-3b-instruct"
    assert EngineConfig(model="Qwen/Qwen2.5-VL-7B-Instruct-AWQ").model_version \
        == "qwen2.5-vl-7b-instruct-awq"


def test_hai_model_khac_nhau_thi_version_khac_nhau():
    """Nếu trùng, idempotency key trùng -> job của model này trả kết quả của model kia."""
    assert DEFAULT_ENGINE.model_version != ENGINE_3B.model_version


def test_3b_chi_khac_moi_model():
    """Fallback phải giữ NGUYÊN mọi tham số khác, nếu không thì so 3B với 7B là so nhầm."""
    a, b = DEFAULT_ENGINE.to_dict(), ENGINE_3B.to_dict()
    assert {k: v for k, v in a.items() if k != "model"} == {k: v for k, v in b.items() if k != "model"}


def test_to_dict_round_trip():
    """to_dict() cố ý không kèm model_version để round-trip được."""
    assert EngineConfig(**DEFAULT_ENGINE.to_dict()) == DEFAULT_ENGINE
    assert EngineConfig(**ENGINE_3B.to_dict()) == ENGINE_3B
    assert "model_version" not in DEFAULT_ENGINE.to_dict()


def test_max_pixels_khop_ket_qua_T2():
    """Chốt ở T2 từ data/profile.json -> vision_token_budget.chosen_max_pixels.
    Notebook 01 Bước 9.1 kiểm chéo lại với file thật."""
    assert DEFAULT_ENGINE.max_pixels == 1280 * 28 * 28 == 1_003_520
    assert DEFAULT_ENGINE.min_pixels == 256 * 28 * 28


def test_generation_config_tat_dinh():
    """temperature=0 + seed cố định: baseline và cloud phải ra cùng kết quả, nếu không
    thì so sánh Sprint 3 vô nghĩa."""
    assert DEFAULT_GENERATION.temperature == 0.0
    assert DEFAULT_GENERATION.seed == 42
    assert GenerationConfig() == DEFAULT_GENERATION


def test_config_frozen():
    with pytest.raises(Exception):
        DEFAULT_ENGINE.max_pixels = 999      # type: ignore[misc]


# ---------------------------------------------------------------- run_key / dtype

def test_run_key_gom_ca_dtype():
    """fp16 và bf16 cho ra kết quả KHÁC NHAU trên cùng model -> phải ra file khác nhau.

    Ca có thật: Colab cấp Tesla T4 (compute 7.5, không có bf16) -> buộc fp16.
    Hôm sau được L4 -> bf16. Nếu tên file chỉ có model_version, lượt thứ hai thấy 305 dòng cũ
    và bỏ qua sạch, để lại một file trộn hai phép tính.
    """
    assert ENGINE_3B.run_key == "qwen2.5-vl-3b-instruct-bfloat16"
    assert ENGINE_3B_FP16.run_key == "qwen2.5-vl-3b-instruct-float16"
    assert ENGINE_3B.run_key != ENGINE_3B_FP16.run_key


def test_run_key_khac_nhau_giua_model():
    assert DEFAULT_ENGINE.run_key != ENGINE_3B.run_key
    assert DEFAULT_ENGINE.run_key == "qwen2.5-vl-7b-instruct-bfloat16"


def test_fp16_chi_khac_moi_dtype():
    """Fallback fp16 phải giữ NGUYÊN mọi tham số khác, nếu không thì không tách được
    'khác do dtype' với 'khác do thứ khác'."""
    a, b = ENGINE_3B.to_dict(), ENGINE_3B_FP16.to_dict()
    assert {k: v for k, v in a.items() if k != "dtype"} == {k: v for k, v in b.items() if k != "dtype"}
    assert a["model"] == b["model"]


def test_fp16_cung_model_version_khac_run_key():
    """model_version chỉ định danh MODEL. run_key định danh PHÉP TÍNH."""
    assert ENGINE_3B.model_version == ENGINE_3B_FP16.model_version
    assert ENGINE_3B.run_key != ENGINE_3B_FP16.run_key


def test_bf16_nguong_compute_capability():
    """T4=7.5 không đạt; A10G=8.6, L4=8.9, A100=8.0 đều đạt. Guide §1 chốt bf16 vì A10G có native."""
    assert BF16_MIN_COMPUTE_CAPABILITY == (8, 0)
    assert (7, 5) < BF16_MIN_COMPUTE_CAPABILITY      # Tesla T4 -> phải dùng fp16
    assert (8, 6) >= BF16_MIN_COMPUTE_CAPABILITY     # A10G (ml.g5.2xlarge)
    assert (8, 9) >= BF16_MIN_COMPUTE_CAPABILITY     # L4
    assert (8, 0) >= BF16_MIN_COMPUTE_CAPABILITY     # A100


def test_dtype_mac_dinh_van_la_bf16():
    """Đích deploy là A10G (có bf16). fp16 chỉ là nhánh phụ khi GPU không đỡ nổi —
    KHÔNG được để nó thành mặc định."""
    assert DEFAULT_ENGINE.dtype == "bfloat16"
    assert ENGINE_3B.dtype == "bfloat16"
    assert EngineConfig().dtype == "bfloat16"
