# ADR-003: Chọn instance cho SageMaker Async endpoint

**Trạng thái:** 🟡 **Proposed — chưa quyết** · **Ngày:** 2026-07-17

> Quyết sau khi biết AWS duyệt quota cho instance nào. Xem §6.

## Bối cảnh

Guide §1 chốt `ml.g5.2xlarge` (A10G 24GB) với lý do: *"GPU rẻ nhất chứa vừa 7B bf16"*.

**Lý do đó đã biến mất.** T5 (`model-feasibility.md`) chốt **ADJUST sang `Qwen2.5-VL-3B-Instruct`**
vì đề tài là hạ tầng, không phải chọn model. 3B chỉ ~7,1 GB thay vì ~16 GB.

Khi ràng buộc "phải chứa vừa 7B" mất đi, `ml.g5.2xlarge` mất luôn căn cứ ban đầu. ADR này xét lại.

## Các phương án

| | `ml.g5.2xlarge` | `ml.g4dn.xlarge` |
|---|---|---|
| GPU | A10G 24GB (Ampere, cc **8.6**) | T4 16GB (Turing, cc **7.5**) |
| vCPU / RAM | 8 / 32GB | 4 / 16GB |
| **Giá** (ap-southeast-1) | **$2,1204/giờ** | **$1,0304/giờ** |
| **bfloat16** | ✅ | ❌ **không hỗ trợ** |
| 3B vừa? | thừa sức (7,1/24 GB) | ✅ **đã chứng minh** — 14,3/15,4 GB @ util 0,9 |
| Đường lên 7B sau này | ✅ | ❌ 7B bf16 ~16GB, không vừa |
| Số đo đã có | ❌ chưa — cần một lượt bf16 | ✅ **T4 đã đo ở T4/Colab** |

Giá lấy từ **AWS Pricing API**, `ap-southeast-1`, bản công bố **2026-07-16**:
`pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonSageMaker/current/ap-southeast-1/index.json`

## Tiền KHÔNG phải yếu tố quyết định

Đơn giá chênh **2,06 lần** — nghe to, nhưng kiến trúc này **scale-to-zero, idle = $0** (ADR-001).
Cả Sprint 2–3 chỉ đốt vài giờ GPU (benchmark 305 sample ≈ 15 phút kể cả cold start).

**Chênh lệch thật cho toàn dự án: khoảng $5–20.** Đừng để tỉ lệ "rẻ một nửa" đánh lừa — nó áp lên
một con số vốn đã gần bằng không.

## Ba yếu tố thật sự phân biệt

### 1. bfloat16 — và nó khoá cứng, không gỡ được

T4 có compute capability 7,5; bf16 cần ≥ 8,0. vLLM nổ thẳng:

```
ValueError: Bfloat16 is only supported on GPUs with compute capability of at least 8.0.
```

Chọn g4dn = **khoá vĩnh viễn vào fp16**. Guide §1 chốt bf16 vì *"A10G hỗ trợ native"*.

fp16 và bf16 khác dải mũ/định trị; với greedy decoding một sai khác nhỏ đủ lật một token.
Không phải lỗi — chỉ là **hai phép tính khác nhau**, và mọi so sánh phải nằm trong cùng một phép.

### 2. Số đo đã có — g4dn thắng rõ

Colab cấp **Tesla T4**, tức lượt chạy T4 (`run_key = qwen2.5-vl-3b-instruct-float16`) **chính là
bản mô phỏng `ml.g4dn.xlarge`**:

| | Đo được trên T4 fp16 |
|---|---|
| VRAM | 14.285 / 15.360 MB — vừa, còn biên |
| Latency p50 / p95 | 359 / 1.483 ms |
| `load_seconds` | 422,6 s |
| Strict parse / completion | 100% / 100% |
| Accuracy (n=305) | 63,3% · MC +34,4% · TF +37,1% |

Chọn **g4dn** → những số này **là** số của production. Không phải chạy lại gì.

Chọn **g5** → phải chạy **một lượt bf16** trên L4/A100/EC2 để có baseline hợp lệ cho Sprint 3.

### 3. Đường lên 7B

3B là `qwen-research` — **phi thương mại** (T5 §6). Muốn thương mại hoá phải đổi sang 7B/32B
(Apache 2.0). Trên g5 đó là **một dòng config**; trên g4dn thì **không thể** — 7B bf16 không vừa
16GB, mà T4 cũng chẳng có bf16.

Đề tài hiện là học thuật/demo nên không cần thương mại. Nhưng g4dn đóng cửa đó vĩnh viễn.

## Quyết định

**CHƯA QUYẾT.** Chờ kết quả quota AWS (§6).

**Nghiêng về `ml.g5.2xlarge`**, dù g4dn rẻ hơn và đã có sẵn số:

1. **Tiền không đáng kể** ($5–20 cả dự án) → lý do mạnh nhất của g4dn gần như bằng 0.
2. **bf16 là quyết định đã chốt của guide §1**, và Sprint 1 chỉ được *xác nhận hoặc bác bỏ*, không
   được lật vì tiện. Chưa có bằng chứng nào bác bỏ bf16.
3. **Không khoá đường lui.** License 3B phi thương mại; giữ khả năng lên 7B là bảo hiểm rẻ.
4. **A10G nhanh hơn T4 đáng kể** — không phải mục tiêu, nhưng free.

Giá của lựa chọn này: **một lượt chạy bf16** (~50 phút trên L4/A100).

## Hệ quả

### Nếu chốt `ml.g5.2xlarge` (bf16)

- [ ] Chạy lại baseline **bf16** trên Ampere+ → `run_key = qwen2.5-vl-3b-instruct-bfloat16`
- [ ] `sprint2-inputs-qwen2.5-vl-3b-instruct-float16.json` **KHÔNG dùng được** — nó tự dán cảnh báo
- [ ] `EngineConfig.dtype = "bfloat16"` (mặc định hiện tại) — không đổi code
- [ ] Quota: `ml.g5.2xlarge for asynchronous inference endpoint usage`

### Nếu chốt `ml.g4dn.xlarge` (fp16)

- [ ] `finchart/config.py`: đổi mặc định sang `ENGINE_3B_FP16`, ghi rõ lý do phần cứng
- [ ] Số fp16-T4 hiện tại **trở thành** số của record — không chạy lại gì
- [ ] Viết lại phần instance của ADR-001 và `architecture-v1.md`
- [ ] Xác nhận 4 vCPU / 16GB RAM đủ để nạp model 7,1GB từ S3
- [ ] Chấp nhận: **hết đường lên 7B**, khoá cứng fp16
- [ ] Quota: `ml.g4dn.xlarge for asynchronous inference endpoint usage`

### Chung cho cả hai

- `container_startup_health_check_timeout_in_seconds` ≈ **1.867** (từ `load_seconds` 422,6 × 3 + 600)
- `InvocationTimeoutSeconds` ≈ **1.872** — phải **≥** health check timeout, xem T5 §8
- `max_concurrent_invocations_per_instance = 1` (ADR-001: `LLM` class không thread-safe)
- `MinCapacity = 0` → idle $0

## 6. ⛔ Quota quyết định thay ta

**Quota GPU mặc định thường là 0** và AWS duyệt mất vài ngày. Cổng Go/No-Go hàng 9 đòi quota
**đã được duyệt**.

```bash
aws service-quotas list-service-quotas --service-code sagemaker \
  --query "Quotas[?contains(QuotaName, 'g5.2xlarge') || contains(QuotaName, 'g4dn.xlarge')].[QuotaName,Value]" \
  --output table
```

Tìm dòng có `asynchronous inference endpoint usage`.

**Request quota cho CẢ HAI ngay hôm nay** (mỗi cái ≥ 2 để còn chỗ update endpoint). Duyệt cái nào
thì đi cái đó; duyệt cả hai thì theo §5.

Đây là dependency **dài nhất** Sprint 1 — nó chờ AWS, không chờ ta. Phát hiện muộn = cả Sprint 2
đứng hình.

## Ghi chú

`ml.g5.xlarge` ($1,9712/giờ) chỉ rẻ hơn `ml.g5.2xlarge` ($2,1204) **7%** nhưng cắt nửa vCPU/RAM.
Không đáng. Nếu đi hướng A10G thì lấy thẳng `2xlarge`.
