# ĐỀ XUẤT ĐỀ TÀI

## Xây dựng hạ tầng cloud phân tán cho VLM hỏi đáp biểu đồ tài chính

**Tên tiếng Anh:** *Infrastructure as Code for a Distributed Financial Chart VLM Inference System*

**Định hướng:** AI/Cloud Engineering – Multimodal Inference Infrastructure  
**Thời gian thực hiện:** 6 tuần – 3 sprint  
**Phạm vi triển khai:** Cloud-ready; AWS là reference architecture, local dùng cho phát triển và kiểm thử  
**Benchmark dự kiến:** FinChart-Bench

---

## 1. Bối cảnh và lý do chọn đề tài

Biểu đồ tài chính là phương thức phổ biến để trình bày doanh thu, lợi nhuận, tăng trưởng, cơ cấu chi phí và nhiều chỉ số kinh doanh khác. Việc phân tích các biểu đồ này thường yêu cầu đồng thời khả năng nhận biết thông tin trực quan, hiểu câu hỏi ngôn ngữ tự nhiên và thực hiện suy luận trên dữ liệu tài chính.

Vision-Language Model (VLM) cho phép tiếp nhận đồng thời hình ảnh và văn bản, do đó phù hợp với bài toán hỏi đáp trên biểu đồ tài chính. Tuy nhiên, triển khai VLM trong thực tế đặt ra nhiều vấn đề kỹ thuật: mô hình cần nhiều tài nguyên, thời gian phản hồi cao, kết quả có thể thay đổi theo cấu hình suy luận, đầu ra khó kiểm soát và việc phục vụ nhiều yêu cầu đồng thời có thể gây quá tải GPU.

Đề tài tập trung chứng minh khả năng thiết kế và triển khai một hạ tầng cloud phân tán cho VLM. Supabase có thể đảm nhiệm backend/control plane gồm PostgreSQL, Auth, Storage và trạng thái job; AWS đảm nhiệm inference compute và các tài nguyên liên quan. Toàn bộ hạ tầng do nhóm quản lý được khai báo bằng Terraform. Môi trường local không phải yêu cầu bắt buộc ngoài notebook hoặc kiểm thử nhanh. FinChart-Bench được sử dụng làm workload chức năng để chứng minh luồng ảnh–văn bản–kết quả hoạt động end-to-end.

Trong phạm vi 6 tuần, ưu tiên của đề tài là **deployability, reproducibility và correctness của luồng phân tán**. Tối ưu latency, throughput, batching và chất lượng model không phải mục tiêu chính.

## 2. Bài toán

### 2.1. Đầu vào

- Một ảnh biểu đồ tài chính.
- Một câu hỏi bằng ngôn ngữ tự nhiên liên quan đến biểu đồ.
- Tùy loại câu hỏi, hệ thống có thể nhận thêm các phương án trả lời.

### 2.2. Đầu ra

- Câu trả lời của VLM.
- Trạng thái xử lý yêu cầu.
- Thông tin truy vết như phiên bản model, cấu hình inference và thời gian xử lý từng giai đoạn.
- Kết quả đánh giá hoặc thông tin lỗi nếu yêu cầu không thể xử lý.

### 2.3. Các dạng câu hỏi

- True/False.
- Multiple Choice.
- Question Answering.

## 3. Mục tiêu

### 3.1. Mục tiêu tổng quát

Thiết kế và triển khai bằng Infrastructure as Code một hệ thống cloud phân tán có thể tiếp nhận ảnh biểu đồ, điều phối VLM inference và trả kết quả cho người dùng.

### 3.2. Mục tiêu cụ thể

1. Khảo sát FinChart-Bench và chạy thành công một VLM baseline trên một tập con của benchmark.
2. Xây dựng inference module có giao diện đầu vào/đầu ra thống nhất và khả năng lưu cấu hình thực nghiệm.
3. Xây dựng API bất đồng bộ và GPU inference worker hoặc managed inference endpoint, tránh giữ kết nối HTTP trong toàn bộ thời gian model xử lý.
4. Quản lý vòng đời job với các trạng thái `pending`, `submitted`, `processing`, `completed` và `failed`.
5. Triển khai các cơ chế cơ bản gồm validation, timeout, retry và idempotency.
6. Theo dõi job state, deployment state, error log và các chỉ số vận hành tối thiểu.
7. Khai báo bằng Terraform các tài nguyên cloud thuộc phạm vi dự án.
8. Chứng minh khả năng tạo mới, cập nhật và teardown hạ tầng có kiểm soát.
9. Triển khai thành công end-to-end mà không yêu cầu dịch vụ chính phải chạy trên máy cá nhân.

## 4. Câu hỏi kỹ thuật

Đề tài tập trung trả lời các câu hỏi sau:

1. Kiến trúc inference bất đồng bộ có thể phục vụ VLM ổn định trên cloud như thế nào?
2. Supabase control plane và AWS inference compute trao đổi trạng thái, object reference và kết quả như thế nào?
3. Terraform có thể tái lập các tài nguyên và quyền truy cập cần thiết đến mức nào?
4. Hệ thống có thể phục hồi job như thế nào khi inference worker bị dừng hoặc khởi động lại?
5. Hệ thống có thể được triển khai và teardown an toàn mà không phụ thuộc vào máy phát triển hay không?

## 5. Dataset và benchmark

Đề tài dự kiến sử dụng **FinChart-Bench**, một benchmark multimodal dành cho khả năng hiểu biểu đồ tài chính của Vision-Language Model. Dữ liệu gồm ảnh biểu đồ, câu hỏi dạng văn bản và đáp án tương ứng. Benchmark cung cấp các nhóm câu hỏi True/False, Multiple Choice và Question Answering.

FinChart-Bench được sử dụng cho hai mục đích:

- Tạo workload thực tế cho inference system.
- Đo mức suy giảm hoặc thay đổi chất lượng khi tối ưu cấu hình triển khai.

Trong quá trình xử lý dữ liệu, các sample liên quan đến cùng một biểu đồ sẽ được quản lý theo `chart_id` hoặc image hash để hỗ trợ caching và tránh leakage nếu cần tạo lại data split.

Nguồn tham khảo:

- [FinChart-Bench Dataset](https://huggingface.co/datasets/Tizzzzy/FinChart-Bench)
- [FinChart-Bench Paper](https://arxiv.org/abs/2507.14823)

## 6. Phạm vi

### 6.1. Must-have

- Notebook khám phá dữ liệu và chạy VLM baseline.
- Một VLM được lựa chọn và chạy được trên inference compute đã chốt.
- Functional benchmark harness xác nhận model trả lời được trên một tập con FinChart-Bench.
- API nhận ảnh và câu hỏi.
- Hàng đợi job và inference worker.
- Lưu trạng thái, kết quả và inference trace.
- Supabase làm backend/control plane hoặc một lựa chọn managed tương đương.
- Validation, timeout, retry và idempotency cơ bản.
- Metrics và logging theo từng request.
- Terraform cho hạ tầng cloud và hướng dẫn triển khai có thể tái lập.
- Object storage cho ảnh đầu vào và inference artifacts.
- Giao diện hoặc API demo tối thiểu.
- Một kịch bản `terraform plan/apply/destroy` được kiểm chứng.

### 6.2. Should-have

- Failure-recovery test khi worker bị dừng giữa quá trình xử lý.
- Dashboard quan sát invocation backlog, job status và error rate.
- Structured output validation.
- CI/CD tối thiểu cho Terraform plan và deployment artifact.
- Secret management và least-privilege IAM.
- Supabase Realtime hoặc polling để cập nhật trạng thái job.

### 6.3. Nice-to-have

- Quantization benchmark.
- Caching, dynamic batching hoặc micro-batching.
- Deterministic calculator cho câu hỏi số học.
- Answer verifier.
- LoRA fine-tuning.
- Model routing giữa model nhỏ và model lớn.

### 6.4. Ngoài phạm vi

- Huấn luyện VLM từ đầu.
- So sánh toàn diện nhiều kiến trúc VLM.
- Ensemble nhiều model.
- Multi-agent system.
- Kubernetes hoặc distributed multi-GPU.
- Multi-region deployment và autoscaling nâng cao.
- Xây dựng một kiến trúc deep learning mới.

## 7. Kiến trúc đề xuất

```mermaid
flowchart TD
    U[Web Client] --> SB[Supabase Auth and PostgreSQL]
    U --> S3[(Amazon S3)]
    SB --> L[Submit Lambda]
    L --> SM[SageMaker Async Endpoint]
    SM --> S3
    SM --> N[SNS Success or Failure]
    N --> R[Result Lambda]
    R --> SB
    SM --> C[CloudWatch]
```

Reference architecture được khóa theo hướng managed service:

- **Supabase** làm control plane: Auth, PostgreSQL, job state và Realtime nếu cần.
- **Amazon S3** lưu ảnh đầu vào, SageMaker payload, raw output và benchmark artifact.
- **AWS Lambda** tiếp nhận job metadata, gọi SageMaker Async và xử lý callback.
- **SageMaker Asynchronous Inference** chạy custom container chứa VLM runtime. Endpoint có thể scale về 0 khi không có workload; cold-start được chấp nhận vì latency không phải mục tiêu chính.
- **Amazon SNS** phát success/failure notification sau inference.
- **CloudWatch** lưu log và metrics tối thiểu.

Không triển khai SQS riêng trong must-have vì SageMaker Async đã có hàng đợi nội bộ. ECS/EC2 GPU chỉ được ghi nhận là phương án thay thế trong Architecture Decision Record, không triển khai song song.

### 7.1. Web client

- Upload ảnh biểu đồ.
- Nhập câu hỏi và phương án trả lời nếu có.
- Nhận job ID và theo dõi trạng thái.
- Hiển thị đáp án, latency và thông tin inference cơ bản.

### 7.2. Async API

- Dùng Supabase API/Edge Function hoặc một API mỏng để tạo job.
- Cấp presigned URL để client upload ảnh trực tiếp lên S3.
- Kiểm tra định dạng và kích thước ảnh.
- Chuẩn hóa request và tạo idempotency key.
- Ghi nhận job và gọi Submit Lambda/SageMaker Async bằng S3 URI.
- Cung cấp endpoint truy vấn trạng thái và kết quả.
- Không trực tiếp giữ model trong process API.

### 7.3. Asynchronous job orchestration

- SageMaker Async tách vòng đời HTTP request khỏi GPU inference.
- Submit Lambda lưu `inference_id`, input S3 URI và job correlation ID vào Supabase.
- SNS success/failure topic kích hoạt Result Lambda.
- Result Lambda đọc output S3 URI và cập nhật trạng thái cuối cùng về Supabase.
- Retry và timeout được cấu hình tại Lambda/SageMaker; failure state phải truy vết được.

### 7.4. VLM inference container

- Custom container cung cấp SageMaker inference contract và đóng gói model runtime.
- vLLM được ưu tiên nếu VLM được chọn nằm trong danh sách model multimodal được hỗ trợ; nếu không, dùng Transformers handler nhưng không thay đổi kiến trúc cloud.
- Load model một lần khi endpoint khởi động.
- Warm-up trước khi nhận traffic.
- Tiền xử lý ảnh và xây dựng multimodal prompt.
- Thực hiện inference với cấu hình được version hóa.
- Ghi nhận inference latency, token count, RAM và VRAM.

### 7.5. Object storage

- Amazon S3 lưu ảnh biểu đồ đầu vào, SageMaker payload, raw result và benchmark artifact.
- Tách binary object khỏi orchestration message và database.
- Áp dụng lifecycle policy để tự động dọn artifact tạm thời và kiểm soát chi phí.

### 7.6. Result and trace store

- Lưu job status và kết quả.
- Lưu model version, prompt version và inference configuration.
- Lưu lỗi, số lần retry và latency breakdown.

### 7.7. Observability

- Request ID xuyên suốt toàn bộ pipeline.
- Structured logging.
- Metrics về async backlog, API, inference và tài nguyên.
- Dashboard hoặc report tổng hợp kết quả benchmark.

### 7.8. Infrastructure as Code

- Terraform quản lý S3, ECR, Lambda, SNS, IAM, CloudWatch, SageMaker model, endpoint configuration, asynchronous endpoint và autoscaling policy.
- Supabase project là managed dependency; schema, RLS policies, functions và job state được version hóa bằng migration/config.
- Tách environment bằng variables/workspace hoặc module phù hợp.
- Áp dụng least-privilege IAM giữa Lambda, S3, SNS và inference service.
- Terraform output cung cấp endpoint, bucket và resource identifiers cần thiết cho ứng dụng.

## 8. Công nghệ dự kiến

| Thành phần | Công nghệ dự kiến |
|---|---|
| Ngôn ngữ | Python |
| Notebook | Jupyter/Google Colab |
| VLM runtime | vLLM nếu model được hỗ trợ; Transformers handler là fallback |
| Backend/control plane | Supabase PostgreSQL, Auth và Realtime khi cần |
| API/orchestration | Supabase API/Edge Function và AWS Lambda |
| Async queue | Hàng đợi nội bộ của SageMaker Asynchronous Inference |
| Notification | Amazon SNS success/failure topics |
| Object storage | Amazon S3 |
| Container registry | Amazon ECR |
| Inference compute | Amazon SageMaker Asynchronous Inference trên GPU instance |
| Job store | Supabase PostgreSQL |
| Cache | Ngoài must-have |
| Metrics | Amazon CloudWatch |
| Demo UI | Gradio, Streamlit hoặc web client tối thiểu |
| Infrastructure as Code | Terraform |
| Đóng gói local | Docker/Docker Compose ở mức phát triển |
| Load test | Locust hoặc k6 |

Model cụ thể và GPU instance được chốt cuối Sprint 1 dựa trên VRAM, chi phí dự kiến, giấy phép và khả năng tương thích runtime. Deployment path đã được chốt là SageMaker Asynchronous Inference; ECS/EC2 GPU chỉ là phương án fallback nếu custom container không đáp ứng SageMaker contract trong thời gian cho phép.

## 9. Kế hoạch thực hiện

### Sprint 1 — Feasibility và architecture validation

**Mục tiêu:** Xác nhận dataset, model và workload khả thi trước khi xây dựng hạ tầng.

**Công việc:**

- Khảo sát schema và phân bố dữ liệu FinChart-Bench.
- Xây dựng notebook EDA.
- Chạy VLM baseline trên tập con benchmark.
- Chuẩn hóa prompt, answer parser và metric.
- Xác nhận model và inference handler chạy được.
- Thiết kế schema job, object flow và trust boundary giữa Supabase và AWS.
- Viết Architecture Decision Record cho SageMaker Async, inference runtime và ECS fallback.
- Lưu raw prediction để tái sử dụng khi đánh giá.
- Chốt model, runtime, input/output schema và cấu hình baseline.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S1-A1 | `01_finchart_eda.ipynb` | Schema, sample image–question–answer, phân bố task và evaluation subset | Chạy lại được từ đầu và sinh data profile |
| S1-A2 | `02_vlm_baseline.ipynb` | Load model, multimodal prompt, inference, parse answer và evaluate | Sinh được câu trả lời thật trên functional subset |
| S1-A3 | `predictions-baseline.jsonl` | Sample ID, raw output, parsed answer, ground truth và status | Tính lại được metric mà không inference lại |
| S1-A4 | `model-feasibility.md` | Model/runtime, VRAM dự kiến, license, container compatibility và cloud instance | Có quyết định Go/Adjust/No-Go rõ ràng |
| S1-A5 | `architecture-v1.md` | Context diagram, sequence flow, trust boundary và failure points | Thể hiện rõ Supabase–S3–Lambda–SageMaker–SNS |
| S1-A6 | `adr/001-sagemaker-async.md` | Lý do chọn SageMaker Async, vLLM/Transformers runtime và ECS fallback | Nêu rõ trade-off và quyết định cuối sprint |
| S1-A7 | `schemas/inference-contract.json` | Request, response, job states và correlation fields | Dùng chung được cho notebook, Lambda và container |

**Điều kiện hoàn thành:**

- Model chạy thành công trên ít nhất 200–500 sample.
- Có accuracy theo từng nhóm câu hỏi.
- Có bằng chứng inference handler hoạt động.
- Chốt được model duy nhất cho hai sprint tiếp theo.

**Milestone Sprint 1:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M1.1 – Dataset Ready | Cuối tuần 1 | Tải, đọc và hiểu được FinChart-Bench; xác định schema, task và evaluation subset | Notebook EDA, data profile, danh sách sample hợp lệ |
| M1.2 – Baseline Running | Giữa tuần 2 | Một VLM chạy end-to-end từ ảnh + câu hỏi đến câu trả lời | Notebook inference, raw predictions và execution log |
| M1.3 – Feasibility Confirmed | Cuối tuần 2 | Có functional baseline; chốt model, runtime, control plane và deployment path | Baseline report, ADR và architecture draft |

**Cổng Go/No-Go cuối Sprint 1:**

- **Go:** Model chạy ổn định trên một functional subset, có thể đóng gói inference thành handler/container và kiến trúc cloud đã được chốt.
- **Adjust:** Model chạy được nhưng quá chậm hoặc thiếu VRAM; chuyển sang model nhỏ hơn, quantization hoặc giảm image resolution.
- **No-Go:** Không thể chạy ổn định một VLM phù hợp trên hạ tầng hiện có; thu nhỏ task hoặc chuyển sang inference API nếu phạm vi chương trình cho phép.

### Sprint 2 — Core inference system

**Mục tiêu:** Chuyển prototype từ notebook thành hệ thống inference có cấu trúc.

**Công việc:**

- Tách inference code thành reusable module.
- Xây dựng Terraform modules cho S3, ECR, Lambda, SNS, IAM, CloudWatch và SageMaker Async.
- Version hóa Supabase schema, RLS policy và job lifecycle.
- Xây dựng Async API và cơ chế upload ảnh trực tiếp lên S3.
- Build/push inference container lên ECR và tạo SageMaker asynchronous endpoint.
- Triển khai job lifecycle.
- Lưu result và inference trace.
- Thêm validation, timeout, retry và idempotency.
- Container hóa inference runtime và triển khai reference architecture lên AWS.
- Viết integration test cho luồng end-to-end.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S2-A1 | `infrastructure/` | Terraform modules cho S3, ECR, Lambda, SNS, IAM, CloudWatch và SageMaker Async | `terraform validate` và `terraform plan` thành công |
| S2-A2 | `supabase/migrations/` | Bảng jobs, status, RLS policy, index và update function | Apply migration thành công trên project dev |
| S2-A3 | `inference/` | Dockerfile, SageMaker handler, preprocessing, model config và health check | Container build được và trả response đúng contract |
| S2-A4 | `lambdas/submit-job/` | Nhận job/S3 URI, gọi async endpoint, lưu inference ID | Job chuyển từ `pending` sang `submitted` |
| S2-A5 | `lambdas/result-handler/` | Nhận SNS success/failure, đọc output và cập nhật Supabase | Job chuyển đúng sang `completed` hoặc `failed` |
| S2-A6 | `api/openapi.yaml` hoặc API collection | Upload flow, create job, get status và get result | Chạy được toàn bộ flow bằng API client |
| S2-A7 | `tests/integration/` | Happy path và duplicate/idempotency test | Tạo được một job hoàn chỉnh trên cloud |
| S2-A8 | `deployment-guide.md` | Prerequisite, variables, secrets, apply và smoke test | Thành viên khác có thể triển khai theo tài liệu |

**Điều kiện hoàn thành:**

- Client upload ảnh, gửi request và nhận job ID ngay.
- Worker xử lý job và lưu kết quả thành công.
- Có thể truy vấn trạng thái và kết quả qua API.
- Request trùng không tạo inference ngoài ý muốn.

**Milestone Sprint 2:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M2.1 – Inference Module Ready | Giữa tuần 3 | Code inference được tách khỏi notebook, có interface và configuration rõ ràng | Python module, unit test và CLI inference |
| M2.2 – Cloud Foundation Ready | Cuối tuần 3 | Terraform tạo được S3, ECR, Lambda, SNS, IAM, monitoring và SageMaker resources; Supabase schema được migrate | Terraform plan/apply log, migration log và resource outputs |
| M2.3 – Async Flow Completed | Giữa tuần 4 | API tạo job, SageMaker Async xử lý và SNS/Lambda cập nhật kết quả | API collection, cloud logs và end-to-end demo |
| M2.4 – Core System Integrated | Cuối tuần 4 | Lưu được result/trace; validation, timeout, retry và idempotency hoạt động trên cloud | Integration test, job records và deployment documentation |

**Cổng Go/No-Go cuối Sprint 2:**

- **Go:** Luồng `upload S3 → create Supabase job → SageMaker Async → SNS/Lambda → Supabase result` chạy ổn định và có integration test.
- **Adjust:** Callback hoặc persistence chưa ổn định; ưu tiên hoàn thiện job lifecycle, cắt UI nâng cao và autoscaling nếu cần.
- **No-Go:** Core inference flow chưa chạy end-to-end; Sprint 3 chỉ tập trung hoàn thiện luồng lõi, không triển khai batching hoặc các tính năng mở rộng.

### Sprint 3 — Optimization, reliability và demo

**Mục tiêu:** Đánh giá đặc tính triển khai và hoàn thiện demo.

**Công việc:**

- Hoàn thiện Terraform apply/update/destroy workflow.
- Tối ưu cấu hình inference chỉ khi cần để hệ thống chạy ổn định.
- Thu thập metrics và xây dựng dashboard/report.
- Chạy smoke/concurrency test ở quy mô nhỏ.
- Failure test với invalid payload, inference failure hoặc callback failure.
- Đo chi phí ước tính hoặc thực tế ở mức tổng quan.
- Hoàn thiện Terraform variables, outputs và teardown instructions.
- Kiểm tra corrupted image, oversized request và timeout.
- Hoàn thiện UI demo, tài liệu và báo cáo.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S3-A1 | `terraform-plan.txt` và deployment evidence | Plan cuối, resource outputs và trạng thái apply | Không có lỗi validate/plan; resource inventory khớp kiến trúc |
| S3-A2 | `terraform-destroy-plan.txt` | Teardown plan và danh sách tài nguyên giữ lại/xóa | Chứng minh có thể thu hồi hạ tầng GPU để tránh phát sinh chi phí |
| S3-A3 | `functional-benchmark.md` | Kết quả trên FinChart subset, job completion rate và sample outputs | Chứng minh workload thực chạy qua cloud pipeline |
| S3-A4 | `reliability-test.md` | Invalid input, inference failure, callback failure và idempotency | Mỗi lỗi tạo đúng final state và có trace |
| S3-A5 | `cloud-cost.md` | Resource inventory, pricing assumptions và chi phí ước tính/thực tế | Xác định rõ GPU idle/run cost và teardown strategy |
| S3-A6 | `observability.md` | CloudWatch logs/metrics, correlation ID và troubleshooting flow | Truy vết được một job từ submit đến result |
| S3-A7 | `architecture-final.md` | Deployment, sequence, security boundary và ADR summary | Khớp với tài nguyên Terraform thực tế |
| S3-A8 | `README.md` | Setup, migration, build/push, apply, smoke test và destroy | Người khác có thể tái lập theo hướng dẫn |
| S3-A9 | Demo artifact | UI/API demo và video hoặc script trình diễn | Upload chart và nhận answer end-to-end |
| S3-A10 | Final technical report | Bối cảnh, kiến trúc, triển khai, kiểm thử, limitation và future work | Đủ làm tài liệu nghiệm thu cuối dự án |

**Milestone Sprint 3:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M3.1 – Observability Ready | Giữa tuần 5 | Theo dõi được job state, async backlog, error rate, tài nguyên và cloud cost | CloudWatch dashboard hoặc benchmark logs |
| M3.2 – Infrastructure Reproducible | Cuối tuần 5 | Terraform có thể plan/apply/update; Supabase migrations có thể tái lập | IaC test log, deployment checklist và cost estimate |
| M3.3 – Reliability Validated | Giữa tuần 6 | Hoàn thành functional/concurrency test và các failure scenario chính | Test report, recovery log và test evidence |
| M3.4 – Final Release | Cuối tuần 6 | Demo cloud, Terraform và báo cáo hoàn chỉnh, có thể tái lập | Tagged release, README, demo video và final report |

**Cổng nghiệm thu cuối Sprint 3:**

- Hệ thống chạy end-to-end trên AWS theo tài liệu và Terraform.
- Có bằng chứng về functional quality, deployment reproducibility, resource inventory, cost và reliability cơ bản.
- Có bằng chứng hệ thống xử lý request trùng, inference failure và callback failure đúng trạng thái.
- Có kết luận rõ về deployment architecture được chọn và trade-off của quyết định đó.

### Tổng hợp milestone toàn dự án

| Tuần | Milestone chính | Artifact bắt buộc |
|---|---|---|
| Tuần 1 | Dataset Ready | EDA notebook và data profile |
| Tuần 2 | Feasibility Confirmed | Baseline notebook, prediction file và model decision |
| Tuần 3 | Cloud Foundation Ready | Terraform, Supabase migrations, S3, ECR, Lambda, SNS, IAM và SageMaker Async |
| Tuần 4 | Core System Integrated | Cloud inference flow, persistence và reliability controls |
| Tuần 5 | Infrastructure Reproducible | Terraform workflow, migrations, metrics và cost estimate |
| Tuần 6 | Final Release | Load/failure test, demo và technical report |

## 10. Phương pháp đánh giá

Đánh giá ưu tiên khả năng triển khai và correctness của hệ thống. Các metric latency, throughput, RAM và VRAM được ghi nhận ở mức tham khảo, không phải tiêu chí tối ưu bắt buộc.

### 10.1. Chất lượng mô hình

- Overall accuracy.
- Accuracy theo True/False, Multiple Choice và QA.
- Parse success rate.
- Tỷ lệ câu trả lời không hợp lệ.

### 10.2. Hiệu năng hệ thống

- End-to-end latency và model inference time ở mức quan sát.
- Queue waiting time và backlog.
- Một concurrency test nhỏ để chứng minh hệ thống không khóa luồng API.

### 10.3. Tài nguyên

- Loại compute và resource configuration đã triển khai.
- RAM, VRAM và GPU utilization nếu runtime cung cấp metrics.
- Thời gian load và warm-up model.

### 10.4. Chi phí

- Chi phí inference compute theo workload chuẩn.
- Chi phí trung bình trên mỗi request hoặc mỗi 100 request.
- Chi phí S3, Lambda/SNS và SageMaker inference compute ở mức ước tính.
- Chi phí idle và khả năng scale-to-zero nếu deployment path hỗ trợ.

### 10.5. Độ tin cậy

- Request failure rate.
- Retry success rate.
- Tỷ lệ job được ghi nhận đúng sau inference hoặc callback failure.
- Duplicate-inference rate.
- Cache-hit rate.

### 10.6. Thiết kế benchmark

Functional benchmark sử dụng cùng một tập sample, prompt và generation parameters. Kết quả cần xác nhận ba yếu tố:

1. Chất lượng câu trả lời.
2. Tỷ lệ job hoàn tất đúng trạng thái và lưu đúng artifact.
3. Hạ tầng có thể triển khai lại với chi phí được ghi nhận.

## 11. Kịch bản kiểm thử chính

1. Gửi một request hợp lệ và nhận được kết quả.
2. Gửi nhiều request đồng thời và quan sát asynchronous backlog.
3. Gửi lại request có cùng idempotency key.
4. Dừng worker trong khi job đang được xử lý, sau đó khởi động lại.
5. Gửi ảnh lỗi, ảnh quá lớn hoặc định dạng không hỗ trợ.
6. Ép inference timeout và kiểm tra retry/failure state.
7. Chạy lại một functional subset sau khi redeploy hạ tầng.
8. Kiểm tra cache với cùng ảnh và cùng câu hỏi.

## 12. Kết quả kỳ vọng

- Một hệ thống VLM inference cloud-native được triển khai bằng Terraform.
- Một pipeline benchmark có khả năng tái lập.
- Một báo cáo functional benchmark và trạng thái job end-to-end.
- Một báo cáo resource inventory và chi phí ước tính/thực tế.
- Cơ chế quản lý job, retry, idempotency, caching và trace.
- Báo cáo phân tích sự đánh đổi giữa chất lượng và hiệu năng.
- Demo cho phép upload biểu đồ tài chính và đặt câu hỏi.

## 13. Giá trị học tập và kỹ năng đạt được

### AI và Deep Learning

- Kiến trúc và cách vận hành của Vision-Language Model.
- Multimodal preprocessing và prompting.
- Quantization và inference optimization.
- Đánh giá mô hình multimodal.

### AI Engineering

- Model lifecycle và GPU worker.
- Async API và SageMaker asynchronous orchestration.
- Caching, retry, timeout và idempotency.
- Experiment configuration và model versioning.
- Observability và functional/concurrency testing.
- Containerization và môi trường local phục vụ phát triển.
- Infrastructure as Code và triển khai dịch vụ AWS.

### Data và phân tích

- EDA trên dataset multimodal.
- Thiết kế benchmark có kiểm soát.
- Phân tích trade-off giữa kiến trúc, khả năng vận hành và chi phí.

## 14. Rủi ro và phương án kiểm soát

| Rủi ro | Ảnh hưởng | Phương án |
|---|---|---|
| VLM không vừa GPU hoặc instance quá đắt | Không triển khai được cấu hình dự kiến | Chọn model nhỏ hơn, quantization, giảm resolution hoặc đổi instance |
| Inference quá chậm | Demo mất nhiều thời gian | Giới hạn output token, dùng model nhỏ hơn hoặc chấp nhận async completion |
| Output khó parse | Metric và API không ổn định | Prompt schema, parser và validation rõ ràng |
| Mất nhiều thời gian so sánh model | Vỡ scope | Chốt một model cuối Sprint 1 |
| Fine-tuning không thành công | Chậm tiến độ | Đặt LoRA ngoài must-have |
| Hạ tầng quá phức tạp | Không hoàn thành | Chỉ tách API và inference worker; không microservice hóa parser/calculator |
| Chi phí cloud vượt ngân sách | Không thể duy trì demo | Dùng async scale-to-zero, lifecycle policy, budget alert và destroy environment sau benchmark |
| Terraform thay đổi tài nguyên ngoài ý muốn | Mất ổn định hoặc tăng chi phí | Review plan, remote state phù hợp, tagging và teardown checklist |
| Dataset không phù hợp toàn bộ use case | Benchmark thiếu đại diện | Dùng benchmark subset có kiểm soát và mô tả limitation |

## 15. Tiêu chí thành công

Đề tài được xem là hoàn thành khi:

1. Một VLM có thể trả lời câu hỏi trên FinChart-Bench thông qua hệ thống được triển khai trên AWS.
2. Hệ thống hỗ trợ job bất đồng bộ và lưu được kết quả cùng inference trace.
3. Có cơ chế validation, timeout, retry và idempotency hoạt động.
4. Terraform có thể plan/apply và có hướng dẫn destroy; Supabase schema/migration được version hóa.
5. Báo cáo được functional accuracy, job completion, resource inventory và chi phí.
6. Có ít nhất một failure-recovery scenario được kiểm chứng.
7. Có Terraform, tài liệu triển khai/teardown và demo end-to-end có thể tái lập.

## 16. Tóm tắt đề xuất

Đề tài xây dựng hạ tầng cloud phân tán cho VLM hỏi đáp biểu đồ tài chính. FinChart-Bench được sử dụng làm functional workload để xác nhận hệ thống hoạt động, thay vì làm trung tâm của một nghiên cứu so sánh model. Supabase đảm nhiệm backend/control plane; S3, Lambda, SageMaker Async và SNS đảm nhiệm object flow, orchestration, GPU inference và callback; Terraform cùng database migrations bảo đảm hạ tầng có thể tái lập. Đóng góp chính nằm ở Infrastructure as Code, luồng job bất đồng bộ, tích hợp xuyên dịch vụ, IAM, observability và failure recovery. Kết quả cuối cùng là một proof-of-architecture được triển khai hoàn toàn trên cloud trong phạm vi 6 tuần.

## 17. Tài liệu kiến trúc tham khảo

- [Amazon SageMaker Asynchronous Inference](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference.html)
- [SageMaker inference deployment options](https://docs.aws.amazon.com/sagemaker/latest/dg/deploy-model-options.html)
- [Autoscaling asynchronous endpoints](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-autoscale.html)
- [GPU resource requirements on Amazon ECS](https://docs.aws.amazon.com/AmazonECS/latest/APIReference/API_ResourceRequirement.html)
