# Sprint 1 — Checklist trạng thái

> Cập nhật lần cuối: **2026-07-17** · Nguồn sự thật: [sprint-1-implementation-guide.md](sprint-1-implementation-guide.md)
>
> Ký hiệu: ✅ xong & đã kiểm chứng · 🟡 xong một phần · ⬜ chưa làm · ⛔ chặn việc khác

---

## 1. Bản đồ artifact

| ID | File | Task | Trạng thái |
|---|---|---|---|
| S1-A1 | `notebooks/01_finchart_eda.ipynb` → `data/profile.json` | T2 | ✅ |
| S1-A2 | `notebooks/02_vlm_baseline.ipynb` | T4 | ✅ chạy 3B fp16 |
| S1-A3 | `data/predictions-baseline-<run_key>.jsonl` | T4 | 🟡 có 3B **fp16**, thiếu bf16 |
| S1-A4 | `docs/model-feasibility.md` | T5 | ✅ **ADJUST → 3B** |
| S1-A5 | `docs/architecture-v1.md` | T6 | ⬜ |
| S1-A6 | `docs/adr/001-sagemaker-async.md` | T6 | ⬜ |
| — | `docs/adr/003-instance-selection.md` | T6 | 🟡 Proposed — chờ quota |
| S1-A7 | `schemas/inference-contract.json` | T7 | ⬜ |
| S1-A8 | `finchart/` (Python package) | T3 | ✅ 59 test xanh |

**4/8.** Ngoài ra Sprint 1 đã sinh thêm `data/samples.jsonl` — không có trong guide nhưng T4 phụ thuộc vào nó (xem §5).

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

## 4.3. T4 — Kết quả lượt chạy đầu (3B · float16 · Tesla T4)

`run_key = qwen2.5-vl-3b-instruct-float16` · 2026-07-17 · **305/305, 0 failed**

| Nhóm | n | Accuracy | Mốc đoán bừa | **Lift** |
|---|---|---|---|---|
| multiple_choice | 100 | 76,0% | 41,6% | **+34,4%** |
| true_false | 104 | 87,5% | 50,4% | **+37,1%** |
| qa | 101 | 25,7% | 0% | +25,7% |
| **Overall** | 305 | **63,3%** | | |

**Model thật sự đọc biểu đồ, không đoán.** Bằng chứng mạnh nhất là phân bố đáp án, không phải accuracy:
model trả `C` **37,0%** trong khi ground truth có C 41,6% (lệch lớn nhất 7,8%). Nếu bấm theo quán tính
thì đã thấy C ở 60–80%. Đây là phép kiểm cổng guide §9 **không có**.

| Chỉ số | Giá trị | Ngưỡng |
|---|---|---|
| `strict_parse_rate` | **100%** (305/305 `ok`) | ≥ 85% |
| `job_completion_rate` | **100%** | ≥ 0,95 |
| `finish_reason` | 100% `stop` | không câu nào bị cắt |
| QA rò rỉ đơn vị | **0/101** | sai lệch #4 ăn trọn |
| Prompt tokens p95 / max | 1.438 / 1.469 | < 6.000 |
| Latency p50 / p95 | 359ms / 1.483ms | |
| `load_seconds` | **422,6s** | phần lớn là `torch.compile` |
| VRAM | 14.285 / 15.360 MB | = `gpu_memory_utilization` 0,9, **không** phải nhu cầu thật |

### EDA dự báo trúng (trước khi load model)

| | Bước 5 notebook 01 dự báo | Đo thật |
|---|---|---|
| Prompt tokens tệ nhất | ~1.786 | 1.469 (+256 output = 1.725) |
| Ảnh bị co @1280 | 26,2% | 28,9% |

### Ba câu hỏi treo từ EDA — đã đóng

- **`max_pixels` có làm hỏng ảnh lớn?** Không. Ảnh bị co 64,8% vs ảnh nguyên 62,7% (**+2,1%**).
  → **Chốt `1280*28*28`, không nâng, không hạ.**
- **Dung sai QA 5% có quá chặt?** Không. Nới **20 lần** (1% → 20%) chỉ được thêm 12,9 điểm
  (20,8% → 33,7%). Đường cong **phẳng** = model sai thật, không phải lỗi so sánh.
  → **Giữ `QA_RELATIVE_TOLERANCE = 0.05`.** Sai lệch #5 đóng.
- **Prompt QA có ăn?** 0/101 rò rỉ đơn vị. → Sai lệch #4 xác nhận.

### Đọc kết quả

**3B đọc được xu hướng, không đọc được giá trị chính xác.** TF 87,5% và MC 76% là mạnh; QA 25,7%
là yếu, và ta đã loại được cả hai giả thuyết "lỗi đo" (leak = 0, đường cong phẳng). QA đòi trích
2 giá trị khỏi chart rồi làm phép trừ — 3B không kham nổi.

→ **Luận cứ mạnh để chạy 7B.** Đây đúng là quyết định mà Go/No-Go hàng 10 đòi.

### ⚠️ Đây KHÔNG phải baseline chính thức

`dtype=float16` vì Colab cấp Tesla T4 (compute 7,5, không có bf16). Đích deploy là A10G bf16.
Sprint 3 so "local vs cloud" sẽ không tách được "khác do pipeline" với "khác do độ chính xác số học".

- [ ] Chạy lại **bf16 trên Ampere+** (Colab L4/A100 hoặc EC2 g5.2xlarge) → mới là S1-A3 của record
- [ ] `sprint2-inputs-*-float16.json` **chỉ dùng nếu Sprint 2 deploy fp16** — hiện đã tự dán cảnh báo

### Bug đã sửa: `invocation_timeout_seconds`

Guide §12 bảo `latency p95 × 3` → với p95 = 1,5s ra **4 giây**. Nhưng `InvocationTimeoutSeconds`
của SageMaker async tính **cả thời gian nằm hàng đợi**, mặc định AWS là 900s. Với scale-to-zero,
cold start 5–10 phút → **mọi request hết hạn trước khi container kịp dậy**.

Công thức mới: `max(900, load_seconds*3 + 600 + p95*3)` → **1.872s**. Ràng buộc bắt buộc:
`invocation_timeout (1872) >= health_check_timeout (1867)`.

---

## 5. T5 → T7 ⬜

| Task | Artifact | Phụ thuộc |
|---|---|---|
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

Số dưới đây từ lượt **3B float16 trên T4** — xem §4.3 về vì sao nó chưa phải baseline chính thức.

| # | Điều kiện | Ngưỡng | Thực tế | |
|---|---|---|---|---|
| 1 | Model chạy trên eval subset | ≥ 200 sample | **305** | ✅ |
| 2 | Job completion rate | ≥ 0,95 | **1,00** | ✅ |
| 3 | Strict parse rate | ≥ 0,85 | **1,00** | ✅ |
| 4 | Accuracy theo từng nhóm câu hỏi | có | 3 nhóm | ✅ |
| 5 | Prompt tokens p95 | < 6.000 | **1.438** | ✅ |
| 6 | VRAM peak | < 22GB | 14,3GB trên T4 | 🟡 số của T4, không chuyển sang A10G |
| 7 | `pytest tests/unit` | xanh | **77 test** | ✅ |
| 8 | Notebook không chứa logic | đúng | chỉ gọi `finchart/` | ✅ |
| 9 | Quota GPU SageMaker | ≥ 1, **đã duyệt** | — | ⛔ **chưa bắt đầu** |
| 10 | Chốt đúng một model cho S2–S3 | đúng | — | ⬜ cần số 7B để quyết |
| 11 | 7 artifact S1-A1..A7 | đủ | A1,A2,A3 | 🟡 3/7 |
| **+** | **MC lift vượt mốc 41,6%** | *thêm mới, §6 #7* | **+34,4%** | ✅ |

**9/12 xanh.** Ba cái còn lại đều là quyết định hoặc chờ AWS, không phải kỹ thuật:

- **#9 quota** — chưa bắt đầu, và đây là dependency **dài nhất** sprint
- **#10 chốt model** — 3B mạnh ở TF/MC nhưng yếu hẳn ở QA (25,7%). Cần số 7B mới quyết được
- **#6 VRAM** — chỉ đo được thật trên card ~24GB

---

## 9. Bước tiếp theo

1. **Request quota AWS** — hôm nay, không chờ gì cả (§7)
2. **T1 scaffolding** — `git init` trước tiên; hiện đang không có version control
3. **T3 `finchart/`** — theo cột phải của §6, không theo guide
4. Kẹt chờ quota/Colab → nhảy sang **T6** hoặc **T7**, cả hai độc lập
