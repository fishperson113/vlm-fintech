# Model Feasibility Report

**Ngày:** 2026-07-17 · **Quyết định:** **ADJUST** — dùng `Qwen2.5-VL-3B-Instruct` thay cho 7B

Artifact **S1-A4** · Task T5 · Sprint 1

---

## 1. Cấu hình đã kiểm chứng

| Hạng mục | Giá trị | Nguồn |
|---|---|---|
| Model | `Qwen/Qwen2.5-VL-3B-Instruct` | **đổi so với guide §1**, xem §5 |
| Revision | `66285546d2b821cf421d4f5eb2576359d3770cd3` | pin cứng ở Sprint 2 |
| **License** | ⚠️ **`qwen-research` — PHI THƯƠNG MẠI** | xem §6 |
| vLLM | `0.25.1+cu129` | pin vào Dockerfile |
| transformers | `5.13.1` | pin vào Dockerfile |
| torch | `2.11.0+cu129` | pin vào Dockerfile |
| dtype | **`float16`** | **đổi so với guide §1** (bf16), xem §3.1 |
| max_model_len | 8192 | |
| max_pixels | `1280*28*28` = 1.003.520 | chốt từ T2, xác nhận ở T4 (§4.3) |
| min_pixels | `256*28*28` = 200.704 | |
| gpu_memory_utilization | 0.90 | |
| Dataset | `Tizzzzy/FinChart-Bench` @ `d3cea12aa1c5ccc5b5a891d28ce2a165a7ee45ff` | |
| Eval subset | 305 câu / 52 chart, seed 42 | đóng băng cho cả 3 sprint |

> **Bẫy cài đặt vLLM.** Bản mặc định trên PyPI là build **CUDA 13**; Colab có torch cu128 →
> `ImportError: libcudart.so.13`. Đã kiểm tra GitHub releases: từ v0.22.1 tới v0.25.1 mỗi bản
> chỉ có **2 wheel GPU** — mặc định (cu13) và `+cu129`, **không có cu128**. Phải cài đúng wheel
> `+cu129`. Công thức tên wheel trong docs vLLM ghi `manylinux_2_35` là **sai**, thật ra là
> `manylinux_2_28`. Sprint 2 chọn base image **CUDA 12.9** để khớp.

## 2. Số đo thực tế

**Đo trên Tesla T4 (Colab), `float16`, n=305.**

| Chỉ số | Giá trị | Ghi chú |
|---|---|---|
| Model load | **422,6 s** | phần lớn là `torch.compile` + capture 51 CUDA graph, **không phải** tải weights |
| Warmup | gộp trong load | |
| VRAM peak | **14.285 / 15.360 MB** | = `gpu_memory_utilization` 0,9 — **không phải nhu cầu thật của model** |
| Latency p50 / p95 | **359 / 1.483 ms** | guide ước 5–15 s/sample; thực tế nhanh hơn ~10 lần |
| Prompt tokens p50 / p95 / max | 919 / **1.438** / 1.469 | so với `max_model_len` 8.192 → dùng ~21% |
| Model trên đĩa | **7,1 GB** | `hf_cache_mb = 7254` |
| `finish_reason` | 100% `stop` | không câu nào bị cắt |

### 2.1. EDA (T2) dự báo trúng — trước khi load model

| | Dự báo (notebook 01, Bước 5) | Đo thật |
|---|---|---|
| Prompt tokens tệ nhất | ~1.786 | 1.469 (+256 output = 1.725) |
| Ảnh bị co @ `max_pixels` | 26,2% | 28,9% |

Phép tính vision-token làm khi chưa có GPU đã đúng. `max_model_len = 8192` **không phải** ràng buộc.

## 3. Chất lượng trên eval subset (n=305)

| Nhóm | n | Accuracy | Mốc đoán bừa | **Lift** |
|---|---|---|---|---|
| **Overall** | 305 | **63,3%** | — | — |
| true_false | 104 | **87,5%** | 50,4% (`true`) | **+37,1%** |
| multiple_choice | 100 | **76,0%** | 41,6% (`C`) | **+34,4%** |
| qa | 101 | **25,7%** | 0% | +25,7% |

Parse success (ok + recovered): **100%** · Strict (ok): **100%** · Job completion: **100%** (0 failed)
QA relative tolerance: **5%**

### 3.1. Model thật sự đọc biểu đồ — bằng chứng, không phải accuracy

Accuracy đứng một mình không chứng minh gì: `return "C"` được **41,6%** trên dataset này mà không
cần GPU. Bằng chứng nằm ở **phân bố đáp án model trả ra**:

| | model trả | ground truth | lệch |
|---|---|---|---|
| MC `C` | **37,0%** | 41,6% | −4,6% |
| MC lệch lớn nhất (`D`) | 22,0% | 14,2% | +7,8% |
| TF `true` | 54,8% | 50,4% | +4,4% |

Nếu model bấm `C` theo quán tính, ta đã thấy C ở 60–80%. Nó trả **37%** — thấp hơn cả tỉ lệ thật.
Ghép với lift +34,4% → **nó đọc, không đoán**.

> Cổng Go/No-Go của guide §9 **không có** phép kiểm này, nên một model chỉ biết trả `"C"` vẫn pass
> được cả 11 hàng. Đây là hàng bổ sung.

### 3.2. QA yếu — và đã loại được mọi giả thuyết "lỗi đo"

QA 25,7% là **năng lực thật của 3B**, không phải lỗi đo. Hai phép kiểm độc lập:

- **Rò rỉ đơn vị: 0/101.** Không lần nào model viết "million"/"billion". Prompt QA ăn trọn.
- **Đường cong dung sai phẳng:** nới 20 lần (1% → 20%) chỉ được thêm 12,9 điểm (20,8% → 33,7%).
  Nếu chấm quá chặt, đường cong đã dốc.

| tolerance | 1% | 2% | **5%** | 10% | 20% |
|---|---|---|---|---|---|
| QA accuracy | 20,8% | 22,8% | **25,7%** | 28,7% | 33,7% |

→ **Giữ `QA_RELATIVE_TOLERANCE = 0.05`.**

**Diễn giải:** 3B đọc được **xu hướng** (TF 87,5%, MC 76%) nhưng không đọc được **giá trị chính xác**
(QA 25,7%). Hợp lý — QA đòi trích 2 giá trị khỏi biểu đồ rồi làm phép tính.

### 3.3. `max_pixels` không gây thiệt hại

28,9% ảnh vượt 1.003.520 px và bị vLLM thu nhỏ (tấm to nhất co 7,9 lần diện tích). Kiểm chứng:

| Nhóm | n | Accuracy |
|---|---|---|
| Ảnh **bị co** | 88 (28,9%) | **64,8%** |
| Ảnh nguyên | 217 (71,1%) | 62,7% |

Chênh **+2,1%** — ảnh bị co còn nhỉnh hơn. → **Chốt `max_pixels = 1280*28*28`, không nâng, không hạ.**

## 4. Ước tính cloud

Giá lấy từ **AWS Pricing API**, region `ap-southeast-1`, bản công bố **2026-07-16**
(`pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonSageMaker/current/`).

| Instance | GPU | $/giờ | bf16 | 3B vừa? |
|---|---|---|---|---|
| `ml.g5.2xlarge` | A10G 24GB | **$2,1204** | ✅ | thừa sức |
| `ml.g4dn.xlarge` | T4 16GB | **$1,0304** | ❌ | ✅ **đã chứng minh** (14,3/15,4 GB) |

**Instance CHƯA CHỐT** — xem [`adr/003-instance-selection.md`](adr/003-instance-selection.md).

| Hạng mục | Giá trị |
|---|---|
| Service quota cần | `ml.g5.2xlarge` **hoặc** `ml.g4dn.xlarge` for asynchronous inference endpoint usage ≥ 1 |
| **Trạng thái quota** | ⛔ **CHƯA REQUEST** — đây là dependency dài nhất, mặc định thường = 0 |
| Chi phí benchmark 305 sample | ~8 phút xử lý + ~7 phút cold start ≈ **$0,26–0,53** |
| Chi phí idle | **$0** — scale-to-zero (MinCapacity=0) |

> **Tiền không phải yếu tố quyết định.** Vì scale-to-zero, cả Sprint 2–3 chỉ đốt vài giờ GPU →
> chênh lệch hai instance khoảng **$5–20 cho toàn dự án**. Thứ phân biệt chúng là **bf16** và
> **đường nâng cấp lên 7B**, không phải giá.

## 5. Quyết định

### **ADJUST** — `Qwen2.5-VL-3B-Instruct` thay cho `Qwen2.5-VL-7B-Instruct`

**Lý do — phạm vi đề tài, không phải giới hạn kỹ thuật:**

1. **Đề tài là hạ tầng, không phải chọn model.** ADR-001 loại Bedrock vì *"không chứng minh được
   năng lực hạ tầng — chính là đề tài"*. Proposal đặt latency và throughput **ngoài** mục tiêu.
   Không có bước fine-tuning. Model là hộp đen với cả hai lựa chọn.
2. **3B đã chứng minh là đủ.** Lift +34,4% (MC) và +37,1% (TF) so với mốc đoán bừa, phân bố đáp án
   bám ground truth → nó thật sự đọc biểu đồ. Đó là toàn bộ thứ đề tài cần chứng minh.
3. **Đổi model là một dòng config.** `EngineConfig(model=...)`; `model_version` suy ra từ đó.
   Kiến trúc không quan tâm. Nâng lên 7B sau này không đụng gì tới Terraform ngoài instance type.
4. **Dataset là cái thước, không phải sản phẩm.** FinChart-Bench tồn tại để Sprint 3 chứng minh
   cloud cho ra đúng kết quả như local. Thước cần *bất biến*, không cần *giống traffic thật*.

**Đánh đổi đã chấp nhận:**

- **QA 25,7%** — 3B không đọc được giá trị chính xác. Demo nên khoanh vào TF/MC, hoặc báo cáo thẳng.
- **License phi thương mại** — xem §6.
- **Không có số của 7B để so.** Chấp nhận có chủ ý: đây là đề tài hạ tầng, không phải bài benchmark model.

### Điều kiện chưa đạt

| | Trạng thái |
|---|---|
| ⛔ Quota GPU SageMaker | **chưa request** — Go/No-Go hàng 9 đòi *đã duyệt* |
| ⬜ Baseline `bfloat16` | số hiện tại là **fp16 trên T4** — xem §7 |
| ⬜ Instance | chưa chốt — ADR-003 |

## 6. ⚠️ License — đọc kỹ

`Qwen2.5-VL-3B-Instruct` **KHÔNG** dùng Apache 2.0. Nó dùng **Qwen RESEARCH LICENSE AGREEMENT**:

> *"Non-Commercial" shall mean **for research or evaluation purposes only**.*
>
> *You are granted... a limited license... **FOR NON-COMMERCIAL PURPOSES ONLY**.*
>
> *If you are commercially using the Materials, you shall request a license from us.*

Nguồn: `https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE`

**3B là con duy nhất trong họ bị vậy:**

| Model | License |
|---|---|
| Qwen2.5-VL-**3B**-Instruct | **qwen-research** — phi thương mại |
| Qwen2.5-VL-**7B**-Instruct | apache-2.0 |
| Qwen2.5-VL-**32B**-Instruct | apache-2.0 |

**Guide §1 sai chỗ này.** Nó nêu *"Apache 2.0"* làm lý do chọn 7B, rồi chỉ định 3B làm fallback —
**mà không kiểm tra license của 3B**. Fallback đó âm thầm phá vỡ chính tiền đề của nó.

**Đánh giá:** Đề tài này là **luận văn học thuật/demo**, đúng phạm vi *"research or evaluation"* mà
license cho phép. **Hợp lệ.**

**Hệ quả phải nói rõ khi bảo vệ:** hệ thống **không** triển khai thương mại được với model này.
Muốn thương mại hoá thì hoặc xin license từ Alibaba Cloud, hoặc đổi sang **7B / 32B (Apache 2.0)** —
việc đó là **một dòng trong `finchart/config.py`**, không đụng tới kiến trúc. Đó chính là giá trị
của việc cô lập engine sau một interface.

## 7. ⚠️ Số hiện tại đo bằng `float16`, không phải `bfloat16`

Colab cấp **Tesla T4** (compute capability **7,5**). bfloat16 cần **≥ 8,0** (Ampere trở lên):

```
ValueError: Bfloat16 is only supported on GPUs with compute capability of at least 8.0.
Your Tesla T4 GPU has compute capability 7.5.
```

| GPU | Compute | bf16 |
|---|---|---|
| Tesla T4 (`ml.g4dn.*`) | 7.5 | ❌ |
| A10G (`ml.g5.*`) | 8.6 | ✅ |
| L4 | 8.9 | ✅ |
| A100 | 8.0 | ✅ |

**Vì sao quan trọng:** fp16 và bf16 khác dải mũ/định trị. Với greedy decoding (`temperature=0`),
một sai khác nhỏ đủ lật một token → đổi đáp án. Nếu baseline là fp16-T4 còn cloud là bf16-A10G,
Sprint 3 so *"local vs cloud"* sẽ **không tách được** "khác do pipeline" với "khác do số học" —
và mất chính giá trị của phép so.

**Hệ quả phụ thuộc ADR-003:**

- Chốt **`ml.g4dn.xlarge` (T4, fp16)** → số hiện tại **là** cấu hình deploy. Không cần chạy lại gì.
- Chốt **`ml.g5.2xlarge` (A10G, bf16)** → phải chạy **một lượt bf16** trên L4/A100 hoặc EC2 g5.

Chống nhầm lẫn: file predictions phân vùng theo `run_key = {model_version}-{dtype}`, và
`sprint2-inputs-*.json` tự dán cảnh báo khi `dtype != bfloat16`.

## 8. Sprint 2 inputs

Bảy giá trị guide §12 đòi. **Mọi số đều gắn nhãn `run_key`** — chép nhầm số fp16-T4 sang container
bf16-A10G là hỏng endpoint.

`run_key = qwen2.5-vl-3b-instruct-float16` · GPU đo: Tesla T4

| Giá trị | Số | Dùng vào |
|---|---|---|
| `load_seconds` | **422,6 s** | `container_startup_health_check_timeout_in_seconds` = **1.867** (×3 + 600s tải S3) |
| `max_pixels` | **1.003.520** | `finchart/config.py` → container |
| VRAM peak | 14.285 MB / 15.360 MB | xác nhận 3B fp16 vừa T4 16GB |
| vLLM / transformers / torch | `0.25.1+cu129` / `5.13.1` / `2.11.0+cu129` | pin cứng Dockerfile; base image **CUDA 12.9** |
| Model revision | `66285546d2b821cf421d4f5eb2576359d3770cd3` | `aws s3 sync` model lên S3 |
| Latency p95 | 1.483 ms | `InvocationTimeoutSeconds` = **1.872** — xem cảnh báo dưới |
| Model trên đĩa | **7,1 GB** | `model_data_download_timeout_in_seconds`, `volume_size_in_gb` |

### ⚠️ `InvocationTimeoutSeconds` — guide §12 sai

Guide bảo *"Latency p95 (nhân 3)"* → 1.483 ms × 3 = **4 giây**.

Nhưng `InvocationTimeoutSeconds` của SageMaker async tính **cả thời gian nằm trong hàng đợi**, không
chỉ lúc xử lý; mặc định AWS là **900 s**. Với scale-to-zero, cold start 5–10 phút → **mọi request sẽ
hết hạn trước khi container kịp khởi động**.

Công thức đúng: `max(900, load_seconds*3 + 600 + p95*3)` = **1.872 s**

**Ràng buộc bắt buộc:** `InvocationTimeoutSeconds (1.872) ≥ container_startup_health_check_timeout (1.867)`.
Vi phạm → job `failed` hàng loạt mà log không nói vì sao.

### Ghi chú cold start cho Sprint 2

`load_seconds = 422,6 s` **phần lớn là `torch.compile` + capture 51 CUDA graph**, không phải tải
weights. vLLM **cache** kết quả compile. Scale-to-zero nghĩa là **cold start thường xuyên** → nếu
container không bake sẵn compile cache, mỗi lần dậy phải compile lại ~7 phút. Cân nhắc bake cache
vào image hoặc nạp từ S3.
