# Sprint 1 — Checklist trạng thái

> Cập nhật lần cuối: **2026-07-17** · Nguồn sự thật: [sprint-1-implementation-guide.md](sprint-1-implementation-guide.md)
>
> Ký hiệu: ✅ xong & đã kiểm chứng · 🟡 xong một phần · ⬜ chưa làm · ⛔ chặn việc khác

---

## 1. Bản đồ artifact

| ID | File | Task | Trạng thái |
|---|---|---|---|
| S1-A1 | `notebooks/01_finchart_eda.ipynb` → `data/profile.json` | T2 | ✅ |
| S1-A2 | `notebooks/02_vlm_baseline.ipynb` | T4 | ⬜ |
| S1-A3 | `data/predictions-baseline.jsonl` | T4 | ⬜ |
| S1-A4 | `docs/model-feasibility.md` | T5 | ⬜ |
| S1-A5 | `docs/architecture-v1.md` | T6 | ⬜ |
| S1-A6 | `docs/adr/001-sagemaker-async.md` | T6 | ⬜ |
| S1-A7 | `schemas/inference-contract.json` | T7 | ⬜ |
| S1-A8 | `finchart/` (Python package) | T3 | ✅ 59 test xanh |

**2/8.** Ngoài ra Sprint 1 đã sinh thêm `data/samples.jsonl` — không có trong guide nhưng T4 phụ thuộc vào nó (xem §5).

---

## 2. T1 — Môi trường và scaffolding 🟡

- [x] `git init`
- [x] `.gitignore`
- [x] `requirements-dev.txt`
- [x] `requirements-gpu.txt` (kèm cảnh báo thứ tự vllm-trước-torch)
- [x] `pyproject.toml` — `dependencies = []` có chủ ý, xem §4.1
- [x] Thư mục: `finchart/`, `schemas/`, `tests/unit/`, `docs/adr/`
- [ ] Ghi lại version `vllm` + `transformers` → pin cứng vào Dockerfile Sprint 2

> Version vllm/transformers **lấy từ Colab ở T4**, không phải máy local — baseline chạy trên Colab
> (guide §2.1 cho phép: nhánh "< 16GB VRAM → chạy baseline thật trên Colab").
> Đó là lý do T1 còn 🟡: một dòng duy nhất, phải chờ T4.

> **Ghi chú môi trường:** baseline chạy trên **Google Colab**, không phải local. Guide §2.1 cho phép
> (nhánh "< 16GB VRAM → chạy baseline thật trên Colab"). Version vllm/transformers vì vậy phải lấy
> **từ Colab** ở T4, không phải từ máy local. Hai số đó đi thẳng vào Dockerfile Sprint 2.

---

## 3. T2 — Dataset và EDA (S1-A1) ✅

Nghiệm thu theo guide §3.5:

- [x] `docs/dataset-schema-mapping.md` đầy đủ, không còn `???` — sinh tự động, không chép tay
- [x] `data/profile.json` tồn tại
- [x] `data/eval-subset.json` tồn tại, có `seed`
- [x] Chọn `max_pixels` **dựa trên số liệu** — không phỏng đoán
- [x] Restart kernel → Run All → chạy sạch từ đầu — đã chạy xanh hết trên Colab

**→ S1-A1 NGHIỆM THU XONG.**

Kiểm chứng đã làm:

- [x] Join **7.019/7.019 = 100%**, `sample_id` unique, 0 câu bị bỏ
- [x] Số ảnh suy từ JSON (1197+1194+1154=3545) khớp đúng số ảnh dataset trả về — hai đường độc lập
- [x] **Kiểm tra bằng mắt (Bước 7)**: câu hỏi khớp đúng biểu đồ → join đúng cả *ngữ nghĩa*, không chỉ cấu trúc
- [x] Tính tất định: chạy local (mock) và chạy Colab (thật) ra cùng subset 305/52

### Ghi chú — dọn sau, không chặn gì

Hai file đang lạc chỗ. Không ảnh hưởng nghiệm thu, `mv` một phát là xong, làm lúc nào cũng được:

| File | Đang ở | Guide/notebook ghi ra |
|---|---|---|
| `dataset-schema-mapping.md` | `artifacts/` | `docs/` |
| `samples.jsonl` | `artifacts/` | `data/` |

- [ ] `mv` về `docs/` và `data/` cho khớp guide — **trước khi T4 viết notebook 02**, vì 02 sẽ đọc `../data/samples.jsonl`

### Ghi chú — bản repo và bản Colab đã lệch 1 dòng

Repo đang giữ bản đã sửa `SyntaxWarning`; Colab đang giữ bản bạn chạy xanh. Diff đúng 1 dòng và đã
kiểm chứng là **không đổi hành vi** (f-string render ra y hệt), nên bản chạy xanh vẫn có giá trị.

- [ ] Chốt bản nào là gốc trước khi T4 đẻ ra notebook thứ hai — lúc đó vấn đề nhân đôi

---

## 4. T3 — Module `finchart/` (S1-A8) ✅

Nghiệm thu guide §4.6: `pytest tests/unit` xanh · notebook chỉ gọi module, không định nghĩa logic.

- [x] `types.py` `config.py` `prompts.py` `parser.py` `metrics.py` `dataset.py` `engine.py`
- [x] **59 test xanh** (`py -m pytest tests/unit -q`)
- [x] Sai lệch #4 (prompt QA ép số trần) — đã làm, có test chứng minh hậu quả nếu không làm
- [x] Sai lệch #6 (MC `choices` dict→list) — `dataset.py` xử lý, có test
- [x] `dataset.load_samples()` đọc `samples.jsonl` → notebook 02 **không được join lại**
- [ ] Sai lệch #5 (`QA_RELATIVE_TOLERANCE`) — hoãn tới T4 **có chủ ý**, xem §4.2

### 4.1. Ràng buộc Lambda — đừng phá

`finchart/__init__.py` **cố ý rỗng**, không re-export gì.

Sprint 2 đóng gói `types.py` + `config.py` + `contract.py` vào Lambda layer chỉ có stdlib.
Nếu ai thêm `from finchart.engine import VLMEngine` vào `__init__.py`, thì `import finchart.types`
sẽ kéo theo PIL → torch → vLLM và Lambda layer vỡ.

`tests/unit/test_dataset.py::test_import_khong_keo_theo_PIL` canh đúng việc này — nó chạy import
trong môi trường giả lập không có PIL. Phá là đỏ ngay, không phải đợi tới Sprint 2 mới biết.

Cùng lý do: `dataset.py` import PIL lazy, `engine.py` import vllm/transformers bên trong hàm.
Nhờ vậy `import finchart.engine` chạy được ở máy không GPU.

### 4.2. Vì sao hoãn #5 tới T4

`QA_RELATIVE_TOLERANCE = 0.05` giữ nguyên như guide — **cố ý**, vì đổi bây giờ là đoán mò.

Thay vào đó `metrics.py` có thêm 2 công cụ để T4 **quyết định bằng số liệu**:

- `qa_tolerance_sweep()` — QA accuracy ở nhiều mức dung sai. Đường cong dốc = ta chấm quá chặt
  (guide §5.2: "QA accuracy thấp nhưng raw output hợp lý = lỗi so sánh"). Phẳng = model sai thật.
- `answer_distribution()` — phân bố đáp án model **trả ra**, để bắt thiên kiến vị trí (§6 #7).

`score()` cũng báo thêm `lift_over_majority` cho mỗi nhóm. Đây mới là con số cần đọc, không phải
accuracy trần.

---

## 5. T4 → T7 ⬜

| Task | Artifact | Phụ thuộc |
|---|---|---|
| **T4** baseline inference | S1-A2, S1-A3 | Cần GPU Colab. `finchart/` đã sẵn sàng |
| **T5** model feasibility | S1-A4 | Cần T4 + **quota AWS** (§7) |
| **T6** architecture + ADR | S1-A5, S1-A6 | Độc lập — làm song song được |
| **T7** inference contract | S1-A7 | Độc lập — làm song song được |

T6 và T7 **không cần GPU và không phụ thuộc gì cả**. Nếu bị kẹt chờ quota hoặc chờ Colab, làm hai cái đó.

---

## 5. Số liệu đã chốt — Sprint sau lấy từ đây

Đo thật từ `data/profile.json`, không phải phỏng đoán. **Không đo lại, chép thẳng.**

| Giá trị | Số | Dùng vào |
|---|---|---|
| `max_pixels` | `1280 * 28 * 28` = **1.003.520** | `finchart/config.py` → container S2 |
| `dataset_revision` | `d3cea12aa1c5ccc5b5a891d28ce2a165a7ee45ff` | pin cứng ở S2 |
| Eval subset | **305 câu / 52 chart** (seed 42) | T4, và Sprint 3 chạy lại **y hệt** |
| Phân bố subset | 34,1% TF · 32,8% MC · 33,1% QA | subset cân → accuracy tổng đọc được |
| Mốc đoán bừa MC | **41,6%** (luôn trả `C`) | mẫu số để đọc accuracy ở T5 |
| Mốc đoán bừa TF | 50,4% (`true`) | dataset cân, tín hiệu sạch |
| Vision token (tệ nhất) | 1.280 / 8.192 → **dư 78%** | token budget **không** phải ràng buộc |
| Ảnh bị thu nhỏ @1280 | **26,2%** | rủi ro mất chữ trên ảnh lớn → kiểm ở T4 |

Chưa có, phải lấy ở T4: `engine.load_seconds`, VRAM peak, latency p50/p95, `prompt_tokens` p95 thật,
version vllm + transformers, kích thước model trên đĩa.

---

## 6. Sai lệch bắt buộc so với guide

EDA đã **bác bỏ** vài giả định của guide. T3 phải theo cột phải, không theo guide.

| # | Guide | Vấn đề | Phải làm |
|---|---|---|---|
| 1 | §3.2 `COLUMN_MAP`/`TYPE_MAP` | Dataset **không có** cột `question`/`answer`/`type` | ✅ Đã thay bằng join `(label, basename)` sau khi cắt `_q<N>` |
| 2 | §3.3 công thức vision token | Chia thừa `/4` — hằng số 28 đã gồm merge 2×2 | ✅ Đã sửa: `clip(pixels)/(28*28)` |
| 3 | §3.4 chọn subset | `sorted(...)[:TARGET_N]` cắt ngang, phá vỡ nhóm chart | ✅ Đã sửa: lấy trọn chart (305 thay vì 300) |
| 4 | §4.2 prompt QA | Ép *"including its unit"* → model trả `"140 million"` → `to_number()` ×1e6 → **sai** dù đọc đúng | ⬜ **T3**: ép số trần, không đơn vị, không dấu phẩy |
| 5 | §4.4 `QA_RELATIVE_TOLERANCE` | 5% rất chặt với **159** đáp án `abs(x) < 1`; có **5** đáp án = 0 | ⬜ **T3/T4**: xem lại sau khi có baseline |
| 6 | §4.2 prompt MC | `choices` là **dict** `{"A".."D"}`, luôn đúng 4 — không phải list | ⬜ **T3** |
| 7 | §9 cổng Go/No-Go | Không có mốc đoán bừa → **pass được bằng model chỉ biết bấm `C`** | ⬜ **T5**: thêm hàng "MC accuracy > 41,6% rõ rệt" |

> **#4 và #7 là hai cái nguy hiểm nhất.** Cả hai đều không gây lỗi, không exception — chúng chỉ
> lặng lẽ cho ra con số sai và bạn kết luận nhầm về model.

---

## 7. ⛔ Việc gấp nhất: quota GPU AWS

**Chưa bắt đầu.** Guide §6 nói làm **ngày 1**; đây là dependency **dài nhất** cả sprint vì phải chờ
AWS duyệt, không chờ bạn.

```bash
aws service-quotas list-service-quotas --service-code sagemaker \
  --query "Quotas[?contains(QuotaName, 'g5.2xlarge')].[QuotaName,Value]" \
  --output table
```

- [ ] Tìm dòng có `asynchronous inference endpoint usage`
- [ ] Nếu `Value = 0` → **request tăng lên 2 ngay hôm nay** (2 để còn chỗ update endpoint)
- [ ] Ghi ngày request vào `docs/model-feasibility.md`

Quota GPU mặc định thường là **0** và duyệt mất vài ngày. Cổng Go/No-Go hàng 9 đòi quota **đã được duyệt**.
Phát hiện muộn = cả Sprint 2 đứng hình.

---

## 8. Cổng Go/No-Go cuối Sprint 1

| # | Điều kiện | Ngưỡng | |
|---|---|---|---|
| 1 | Model chạy trên eval subset | ≥ 200 sample | ⬜ |
| 2 | Job completion rate | ≥ 0,95 | ⬜ |
| 3 | Strict parse rate | ≥ 0,85 | ⬜ |
| 4 | Accuracy theo từng nhóm câu hỏi | có | ⬜ |
| 5 | Prompt tokens p95 | < 6.000 | 🟡 dự báo pass — EDA cho tệ nhất ~1.786 |
| 6 | VRAM peak | < 22GB | ⬜ chỉ đo được ở T4 |
| 7 | `pytest tests/unit` | xanh | ⬜ |
| 8 | Notebook không chứa logic | đúng | ⬜ |
| 9 | Quota GPU SageMaker | ≥ 1, **đã duyệt** | ⛔ chưa bắt đầu |
| 10 | Chốt đúng một model cho S2–S3 | đúng | ⬜ |
| 11 | 7 artifact S1-A1..A7 | đủ | 🟡 1/7 |
| **+** | **MC accuracy vượt rõ 41,6%** | *thêm mới, xem §6 #7* | ⬜ |

---

## 9. Bước tiếp theo

1. **Request quota AWS** — hôm nay, không chờ gì cả (§7)
2. **T1 scaffolding** — `git init` trước tiên; hiện đang không có version control
3. **T3 `finchart/`** — theo cột phải của §6, không theo guide
4. Kẹt chờ quota/Colab → nhảy sang **T6** hoặc **T7**, cả hai độc lập
