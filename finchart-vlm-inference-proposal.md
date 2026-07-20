# ĐỀ XUẤT ĐỀ TÀI

## Xây dựng hạ tầng triển khai có thể tái lập cho VLM hỏi đáp biểu đồ tài chính

**Tên tiếng Anh:** *Reproducible Deployment Infrastructure for a Financial Chart VLM Inference System*

**Định hướng:** AI Engineering – Multimodal Inference and Deployment
**Thời gian thực hiện:** 6 tuần – 3 sprint  
**Phạm vi triển khai:** Platform-agnostic; ưu tiên free tier/free credit trong 1 tháng, không bắt buộc public cloud
**Benchmark dự kiến:** FinChart-Bench

---

## TL;DR

- **Quyết định hạ tầng:** không kích hoạt Azure Pay-As-You-Go cho tháng thử nghiệm vì free quota không bao gồm GPU phù hợp và subscription này có nguy cơ phát sinh phí thật. Azure/AWS/SageMaker chỉ còn là phương án ngoài luồng khi có sponsored credit và GPU quota được xác nhận trước.
- **Stack zero-budget đã chọn:** Lightning AI Free là GPU Studio chính; Modal Starter là GPU serverless fallback/API; Colab hoặc Kaggle dùng cho benchmark theo phiên; Supabase Free cung cấp PostgreSQL, Auth và Storage khi cần luồng multi-user; local dùng cho development, test và orchestration.
- **Kiến trúc:** áp dụng pattern microservice ở mức tối giản với hai deployable boundary: `control-api` quản lý request/job và `inference-service` sở hữu model/GPU. Supabase là managed data layer, không phải một microservice tự vận hành. Parser, preprocessing, calculator và metrics vẫn là module trong inference runtime, không tách riêng.
- **Dữ liệu:** FinChart-Bench là ground truth chức năng cho kiểm thử end-to-end; dataset dưới 1 GB phù hợp với free storage. Model weights nằm trong Hugging Face cache hoặc persistent volume của GPU provider, không truyền qua Supabase ở mỗi request.
- **Automation:** Dockerfile/environment lock, Modal/Lightning definition, migrations và `Makefile`/`Taskfile.yml` tạo thành Deployment/Environment as Code. Terraform không phải artifact bắt buộc vì stack đã chọn không expose hạ tầng bên dưới để quản lý bằng IaC.
- **Tiêu chí thành công:** chạy được luồng `upload → create job → GPU inference → persist result → evaluate against ground truth`, tái lập bằng command chuẩn, có timeout/retry/idempotency và tổng chi phí bắt buộc bằng 0 trong một tháng.

---

## 1. Bối cảnh và lý do chọn đề tài

Biểu đồ tài chính là phương thức phổ biến để trình bày doanh thu, lợi nhuận, tăng trưởng, cơ cấu chi phí và nhiều chỉ số kinh doanh khác. Việc phân tích các biểu đồ này thường yêu cầu đồng thời khả năng nhận biết thông tin trực quan, hiểu câu hỏi ngôn ngữ tự nhiên và thực hiện suy luận trên dữ liệu tài chính.

Vision-Language Model (VLM) cho phép tiếp nhận đồng thời hình ảnh và văn bản, do đó phù hợp với bài toán hỏi đáp trên biểu đồ tài chính. Tuy nhiên, triển khai VLM trong thực tế đặt ra nhiều vấn đề kỹ thuật: mô hình cần nhiều tài nguyên, thời gian phản hồi cao, kết quả có thể thay đổi theo cấu hình suy luận, đầu ra khó kiểm soát và việc phục vụ nhiều yêu cầu đồng thời có thể gây quá tải GPU.

Đề tài tập trung chứng minh khả năng đóng gói và triển khai VLM trên một môi trường có GPU, không khóa vào một cloud provider cụ thể. Stack thử nghiệm ưu tiên Lightning AI và Modal cho GPU, Supabase Free cho persistence/Auth/Storage khi cần multi-user, cùng Colab/Kaggle cho benchmark theo phiên. SQLite/file store vẫn được giữ cho local development và fallback offline. FinChart-Bench được sử dụng làm workload và ground truth chức năng để chứng minh luồng ảnh–văn bản–kết quả hoạt động end-to-end.

Trong phạm vi 6 tuần, ưu tiên của đề tài là **deployability, reproducibility, correctness và chi phí thử nghiệm bằng 0 hoặc nằm trong free credit**. Tối ưu latency, throughput, batching và chất lượng model không phải mục tiêu chính.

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

Thiết kế và triển khai một hệ thống inference có thể tái lập, tiếp nhận ảnh biểu đồ, điều phối VLM inference và trả kết quả cho người dùng trên ít nhất một môi trường hosting phù hợp.

### 3.2. Mục tiêu cụ thể

1. Khảo sát FinChart-Bench và chạy thành công một VLM baseline trên một tập con của benchmark.
2. Xây dựng inference module có giao diện đầu vào/đầu ra thống nhất và khả năng lưu cấu hình thực nghiệm.
3. Xây dựng API/Gradio queue và GPU inference worker hoặc hosted endpoint; dùng bất đồng bộ khi thời gian chờ hoặc cold start đủ dài để cần tách khỏi HTTP request.
4. Quản lý vòng đời job với các trạng thái `pending`, `submitted`, `processing`, `completed` và `failed`.
5. Triển khai các cơ chế cơ bản gồm validation, timeout, retry và idempotency.
6. Theo dõi job state, deployment state, error log và các chỉ số vận hành tối thiểu.
7. Áp dụng một IaC tool phù hợp — Terraform/OpenTofu, Pulumi, Bicep hoặc CDK/CloudFormation — khi target cho phép quản lý resource; nếu hosted platform không expose hạ tầng, bắt buộc dùng Deployment/Environment as Code bằng Dockerfile, lock file, platform config và Makefile/Taskfile.
8. Chứng minh khả năng setup, cập nhật, restart và teardown môi trường có kiểm soát.
9. Triển khai thành công end-to-end trên một target đã chọn; target có thể là hosted platform hoặc local GPU được public qua tunnel an toàn.

## 4. Câu hỏi kỹ thuật

Đề tài tập trung trả lời các câu hỏi sau:

1. Một inference contract thống nhất có thể chạy trên nhiều loại GPU hosting như thế nào?
2. Khi nào cần async job/control plane và khi nào queue tích hợp của Gradio hoặc platform là đủ?
3. IaC tool đã chọn hoặc lớp Deployment as Code có thể tái lập resource, environment và workflow đến mức nào?
4. Hệ thống phục hồi job như thế nào khi GPU worker bị thu hồi, restart hoặc hết free quota?
5. Có thể duy trì một demo dùng được trong một tháng mà không phát sinh chi phí bắt buộc hay không?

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
- GPU inference worker hoặc hosted inference function; queue có thể do ứng dụng hoặc platform cung cấp.
- Lưu trạng thái, kết quả và inference trace.
- Một persistence layer tối thiểu: SQLite/file store cho single-user hoặc Supabase/PostgreSQL khi cần multi-user.
- Validation, timeout, retry và idempotency cơ bản.
- Metrics và logging theo từng request.
- Một lớp automation được version hóa: IaC tool phù hợp nếu target hỗ trợ; nếu không thì Dockerfile/environment lock + platform config + `Makefile` hoặc `Taskfile.yml`.
- Lưu trữ local/persistent volume cho ảnh và artifact; object storage chỉ dùng khi target triển khai yêu cầu.
- Giao diện hoặc API demo tối thiểu.
- Một kịch bản setup/deploy/smoke-test/teardown được kiểm chứng.
- Tổng chi phí bắt buộc trong tháng thử nghiệm bằng 0; nếu dùng free credit phải có spending cap và teardown plan.

### 6.2. Should-have

- Failure-recovery test khi worker bị dừng giữa quá trình xử lý.
- Dashboard quan sát invocation backlog, job status và error rate.
- Structured output validation.
- CI/CD tối thiểu cho deployment artifact hoặc infrastructure plan.
- Secret management và least-privilege IAM.
- Supabase Realtime, polling hoặc Gradio queue để cập nhật trạng thái job.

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
- Cam kết uptime 24/7 hoặc SLA trên free tier.

## 7. Kiến trúc đề xuất

```mermaid
flowchart TD
    U[Web Client or Gradio UI] --> A[control-api and Job Controller]
    A --> S[(Supabase Postgres and Storage)]
    A --> D[Deployment Adapter]
    D --> L[Lightning AI GPU Studio - primary]
    D -. serverless fallback .-> M[Modal GPU Function]
    D -. benchmark only .-> C[Colab or Kaggle Notebook]
    L --> V[inference-service and VLM Runtime]
    M --> V
    C --> V
    V --> S
    V --> O[Logs and Metrics]
    A -. local fallback .-> F[(SQLite or JSONL)]
```

Reference architecture được khóa theo **inference contract**, không khóa theo nhà cung cấp. Deployment adapter chịu trách nhiệm chuyển cùng một request vào target được chọn; phần prompt, preprocessing, parser và metrics không thay đổi giữa notebook, Studio, serverless function hay VM.

Phương án mặc định cho tháng thử nghiệm là **Lightning AI Free** vì model hiện tại đã được chứng minh chạy vừa T4 16 GB. **Modal Starter** là fallback ưu tiên và là lựa chọn chính khi cần endpoint GPU serverless scale-to-zero. **Supabase Free** cung cấp persistence/Auth/Storage cho luồng multi-user; SQLite/JSONL vẫn là local fallback. Colab/Kaggle dùng để chạy benchmark theo phiên. Azure Pay-As-You-Go không được chọn; Azure/AWS chỉ được xem xét lại khi có sponsored credit và quota GPU được duyệt.

### 7.1. Ma trận lựa chọn hosting

Thông tin free tier được kiểm tra ngày **2026-07-20** và phải kiểm tra lại trước khi đăng ký vì quota/pricing có thể thay đổi.

| Phương án | Free trong 1 tháng | Phù hợp với Qwen2.5-VL-3B hiện tại | Vai trò đề xuất | Hạn chế chính |
|---|---|---|---|---|
| **Lightning AI Free** | 15 credit/tháng; số GPU-hour thực tế phụ thuộc giá/máy và phải lấy dashboard làm nguồn cuối | **Có** — T4 16 GB khớp cấu hình fp16 đã benchmark | **Primary:** phát triển, benchmark và host/share demo | Free Studio cần restart mỗi 4 giờ; không cam kết uptime |
| **Modal Starter** | $30 compute credit/tháng, scale-to-zero; T4 khoảng $0,5904/giờ trước CPU/RAM/storage | **Có** — T4 16 GB đã được kiểm chứng | **Fallback cho API:** web function/serverless GPU | Cần adapter Modal; cold start và model cache phải được kiểm soát |
| **Google Colab Free** | GPU miễn phí theo quota động | **Có khi được cấp T4**, baseline đã chạy thành công | Notebook, EDA và benchmark batch | Không phù hợp host API; runtime tối đa thường 12 giờ và có thể bị thu hồi |
| **Kaggle Notebooks** | Có accelerator miễn phí theo quota/availability tại thời điểm chạy | Có khi được cấp GPU 16 GB phù hợp | Benchmark fallback sau Colab | Không phải always-on endpoint; cần kiểm tra quota trước mỗi đợt chạy |
| **Azure Free Account** | $200 trong 30 ngày cho khách hàng mới | Có nếu được cấp NC-series/Azure ML GPU quota | Cloud fallback khi cần VM/managed endpoint | Không có GPU always-free; credit và GPU quota không được bảo đảm |
| **Azure for Students** | $100 trong 12 tháng, không cần thẻ nếu đủ điều kiện | Tương tự Azure Free Account | Fallback tốt cho sinh viên có quota | Cần xác minh tư cách sinh viên và xin quota GPU |
| **Local + Cloudflare Tunnel** | Không tốn phí nền tảng | **Không với máy hiện tại** — GTX 1650 Ti 4 GB không đủ cho vLLM config đang dùng | Chỉ dùng nếu đổi model/quantization hoặc có máy GPU ≥16 GB | Máy phải bật; không có SLA; cần bảo vệ endpoint |
| **Hugging Face ZeroGPU** | Người dùng free được dùng Space có sẵn, nhưng tài khoản cá nhân phải có PRO để tự host ZeroGPU Space | VRAM đủ nhưng runtime có giới hạn, chỉ hỗ trợ Gradio và không hỗ trợ `torch.compile` | Không chọn trong strict zero-budget | Không miễn phí để tự host; daily quota và queue |
| **AWS SageMaker Async** | Không có GPU free tier mặc định; có thể dùng credit nếu sẵn có | Có với `ml.g4dn.xlarge` hoặc lớn hơn | Phương án cloud nâng cao, không còn là must-have | Quota GPU, chi phí và số lượng service lớn hơn nhu cầu demo |

Nguồn chính thức:

- [Lightning AI pricing](https://lightning.ai/pricing) và [hướng dẫn host demo](https://lightning.ai/docs/overview/host-web-apps/host-demos).
- [Lightning AI account creation](https://lightning.ai/docs/platform/overview/faq/create-account).
- [Modal pricing](https://modal.com/pricing) và [Modal GPU support](https://modal.com/docs/guide/gpu).
- [Modal Workspaces and account verification](https://modal.com/docs/guide/workspaces).
- [Google Colab FAQ](https://research.google.com/colaboratory/faq.html).
- [Kaggle Notebooks documentation](https://www.kaggle.com/docs/notebooks).
- [Azure Free Account](https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account) và [Azure for Students](https://azure.microsoft.com/en-us/free/students/).
- [Hugging Face ZeroGPU](https://huggingface.co/docs/hub/en/spaces-zerogpu).
- [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/).
- [AWS Free Tier](https://aws.amazon.com/free/) và [AWS Free Tier FAQ](https://aws.amazon.com/free/free-tier-faqs/).

### 7.2. So sánh chiến lược hạ tầng và khả năng đăng ký

#### 7.2.1. Công cụ quản lý hạ tầng

| Chiến lược | Loại | State/resource lifecycle | Provider phù hợp | Giá trị học tập | Quyết định cho đề tài |
|---|---|---|---|---|---|
| **Terraform/OpenTofu** | IaC declarative, HCL | Có plan/state/drift workflow | Azure, AWS, GCP, Kubernetes và provider có API | Cao, gần chuẩn IaC phổ biến | Ưu tiên nếu chọn cloud/IaaS; OpenTofu là lựa chọn open-source tương thích workflow Terraform |
| **Pulumi Python** | IaC bằng general-purpose language | Có stack/state/preview/update | Azure, AWS, GCP, Kubernetes | Cao và dùng chung Python với inference code | Lựa chọn multi-cloud tốt nhất nếu nhóm muốn tránh HCL |
| **Azure Bicep** | IaC declarative Azure-native | Azure Resource Manager quản lý deployment state | Chỉ Azure | Cao nếu mục tiêu là Azure | Lựa chọn gọn nhất khi Azure Student/Free và GPU quota đều pass |
| **AWS CDK/CloudFormation** | IaC code-first hoặc template AWS-native | CloudFormation stack quản lý lifecycle | Chỉ AWS | Cao nếu mục tiêu là AWS | Chỉ dùng khi tài khoản có credit và GPU service/quota dùng được |
| **Ansible** | Provisioning/configuration/deployment automation | Không thay thế hoàn toàn resource state của Terraform/Pulumi | GPU VM qua SSH | Cao cho cài driver, Docker, model và service | Ghép với Bicep/OpenTofu/Pulumi nếu chọn một GPU VM |
| **Packer** | Image as Code | Quản lý build artifact, không tạo toàn bộ infrastructure | VM image đa cloud | Trung bình | Nice-to-have; quá scope cho thử nghiệm một tháng |
| **Crossplane + Helm/Kustomize** | Kubernetes control plane + workload config | Reconcile liên tục qua Kubernetes API | Multi-cloud/Kubernetes | Cao nhưng phức tạp | Không chọn; cần cluster trước và quá nặng cho một GPU worker |
| **Platform config + Makefile/Taskfile** | Deployment as Code + workflow automation | Không quản lý cloud resource state | Lightning, Modal, Colab/Kaggle, local | Cao về reproducibility, thấp hơn về IaC | Fallback bắt buộc khi platform không expose resource cho IaC |

Kết luận chiến lược:

- Muốn **IaC multi-cloud và dùng Python**: chọn Pulumi.
- Muốn **gần Terraform nhất**: chọn OpenTofu.
- Đăng ký được **Azure**: ưu tiên Bicep cho scope nhỏ; Pulumi/OpenTofu nếu muốn portability.
- Chọn **AWS**: CDK/CloudFormation hoặc OpenTofu/Pulumi đều hợp lệ.
- Chọn **Lightning/Modal**: không ép Terraform; dùng platform definition + Docker/environment lock + Makefile/Taskfile.

#### 7.2.2. Cổng đăng ký và quyền truy cập

| Target | Điều kiện cần kiểm tra | Card | GPU/free-credit gate | Automation nếu pass | Trạng thái quyết định |
|---|---|---|---|---|---|
| **Lightning AI** | Đăng ký bằng work/university email, Gmail hoặc GitHub; xác minh danh tính/điện thoại; email cá nhân có thể chờ 2–3 ngày làm việc; availability phụ thuộc quốc gia | Không bắt buộc | Dashboard có 15 free credits và cấp được T4/L4 | Platform config + Docker/environment lock + Makefile | `GO` khi `make doctor` thấy GPU ≥16 GB và `make smoke` pass 10 sample |
| **Modal Starter** | Tạo account/workspace; kiểm tra trạng thái verification và yêu cầu payment method thực tế trên account | Phải xác nhận khi đăng ký | Starter hiển thị $30 monthly credit, deploy được T4 function và persistent volume | Modal Python app definition + Makefile | `GO` khi web function chạy smoke test mà không bật paid auto-reload |
| **Supabase Free** | Project tạo được database và Storage; kiểm tra project pause, database size, Storage và egress quota trên dashboard | Không bắt buộc cho Free plan | Không cung cấp GPU; chỉ làm managed data layer | SQL migrations + generated types/config + Makefile | `GO` cho job/result store và ảnh dưới 1 GB; không dùng để chứa model weights |
| **Azure for Students** | Full-time university student, school email và identity verification | Không bắt buộc | Có $100/12 tháng và NC-series/Azure ML GPU quota ≥1 | Bicep hoặc Pulumi/OpenTofu + Ansible/Makefile | `GO` khi credit còn đủ và quota GPU đã approved |
| **Azure Free Account** | Chỉ khách hàng Azure mới; phone/identity và payment verification | Có; có thể có temporary authorization | Có $200/30 ngày nhưng không có GPU always-free; quota GPU ≥1 | Bicep hoặc Pulumi/OpenTofu + Ansible/Makefile | `GO` khi đủ điều kiện new-customer, chấp nhận card và quota GPU pass |
| **Azure Pay-As-You-Go của account đã kiểm tra** | Billing account hoạt động nhưng portal hiện có 0 resource subscription và 0 billing subscription | Có/payment method | Không có recurring free GPU; upgrade cho phép tính phí ngoài free monthly amounts | Bicep/OpenTofu chỉ có ý nghĩa sau khi tạo paid subscription | `NO-GO` cho tháng thử nghiệm; không kích hoạt chỉ để host VLM |
| **AWS account** | Account đăng nhập được chưa đồng nghĩa còn Free Tier credit; kiểm tra plan, credit expiry và service availability | AWS yêu cầu payment method khi mở account | New-customer plan có thể có tới $200/6 tháng; free plan không mở mọi service; g4dn/SageMaker quota phải dùng được | OpenTofu/Pulumi hoặc CDK/CloudFormation + Makefile | `GO` chỉ sau khi xác nhận credit và GPU service/quota; không dựa vào việc login thành công |
| **Colab/Kaggle** | Google/Kaggle account và accelerator entitlement tại thời điểm chạy | Thường không cần cho free notebook | GPU type/quota động; không bảo đảm endpoint | Notebook + environment lock + Makefile wrapper | `GO` cho benchmark/session demo, `NO-GO` cho hosted API |
| **Hugging Face ZeroGPU** | Personal account phải có PRO để tự host ZeroGPU Space | Paid subscription | Daily GPU quota và queue | Space config + Gradio | `NO-GO` trong strict zero-budget |
| **Local hiện tại** | Không cần account | Không | GTX 1650 Ti 4 GB không đủ cho runtime Qwen 3B đã chốt | Docker/environment lock + Makefile | `NO-GO` cho model hiện tại; chỉ pass khi đổi model/quantization hoặc dùng CPU chậm |

Không ghi access token, account ID, card information hoặc credential vào repository. File đánh giá chỉ lưu trạng thái như `available`, `waitlist`, `requires_card`, `no_credit`, `no_gpu_quota` hoặc `rejected`.

#### 7.2.3. Quy trình lựa chọn trong 48 giờ

1. Xác nhận Lightning và Modal bằng `doctor → smoke 10 sample → stop`; đây là hai GPU target thuộc đường triển khai chính.
2. Tạo Supabase Free project, chạy migrations và thử vòng đời một job cùng upload/download một sample; không lưu model weights vào Supabase.
3. Xác nhận Colab/Kaggle còn accelerator entitlement để làm benchmark/session fallback.
4. Ghi kết quả vào `docs/platform-access.md`, không ghi secrets; không dùng quá 20% free credit cho feasibility gate.
5. Chỉ mở lại nhánh Azure/AWS khi có sponsored credit và GPU quota được xác nhận mà không cần chấp nhận paid fallback ngoài chủ đích.
6. Chọn target theo thứ tự: Lightning → Modal → Colab/Kaggle session. Azure Pay-As-You-Go là `NO-GO` trong tháng thử nghiệm.

#### 7.2.4. Fallback khi không đăng ký được platform

Nếu mọi hosted target đều fail registration/quota, scope chuyển sang **Reproducible Inference Workflow**:

- Makefile/Taskfile, Python CLI, Dockerfile/environment lock và SQLite/JSONL vẫn là artifact bắt buộc.
- `make setup`, `make test`, `make doctor`, `make benchmark` và `make clean` phải chạy tái lập được.
- Baseline VLM thật chạy theo phiên trên Colab/Kaggle nếu account notebook khả dụng; không tuyên bố có hosted endpoint hoặc uptime.
- Nếu cả notebook GPU cũng không khả dụng, phải đổi sang model/quantization vừa 4 GB hoặc dùng CPU cho smoke test; đây là thay đổi scope cần ghi bằng ADR.
- Makefile không thay thế GPU và không được trình bày là IaC. Đóng góp lúc này là Deployment/Environment as Code cùng workflow automation, không phải cloud provisioning.

### 7.3. Quyết định deployment và cổng fallback

Thứ tự thử nghiệm được chốt như sau:

1. **Lightning AI Free**: chạy lại 10 sample smoke test, sau đó benchmark subset và bật Gradio demo.
2. **Modal Starter**: serverless GPU fallback; ưu tiên khi cần API độc lập, scale-to-zero hoặc Lightning restart gây gián đoạn quá lớn.
3. **Supabase Free**: managed PostgreSQL/Auth/Storage cho job, result, trace và ảnh cần truyền giữa control plane với GPU service; local vẫn dùng SQLite/JSONL.
4. **Colab/Kaggle**: giữ làm session-based benchmark fallback, không dùng làm dịch vụ web.
5. **Azure/AWS**: rời khỏi đường triển khai mặc định; chỉ kích hoạt lại bằng ADR khi có sponsored credit và GPU quota đã được xác nhận.
6. **Makefile-first local workflow**: kích hoạt khi không có hosted target; phải kèm session GPU hoặc model-adjust ADR vì máy local 4 GB không chạy được model hiện tại.

Một target đạt yêu cầu khi có GPU **tối thiểu 16 GB VRAM**, lưu được ít nhất **10–15 GB** cho model 7,1 GB cùng dataset dưới 1 GB và artifacts, chạy được dependency đã pin, xuất được demo/API, đồng thời có cơ chế dừng tài nguyên trước khi phát sinh phí.

#### 7.3.1. Áp dụng pattern microservice ở mức tối giản

Kiến trúc áp dụng các nguyên tắc của microservice nhưng chỉ tạo **hai deployable service có lý do vận hành rõ ràng**:

| Boundary | Trách nhiệm | Deployment dự kiến | Không sở hữu |
|---|---|---|---|
| `control-api` | Auth integration, validation, tạo `job_id`, idempotency, trạng thái job, signed object reference và trả kết quả cho UI | Gradio/FastAPI trên Lightning hoặc một free CPU/web runtime | Không load model và không giữ GPU |
| `inference-service` | Load/cache model, preprocessing, inference, parse output, ghi latency/VRAM và callback/persist result | Lightning GPU runtime hoặc Modal GPU function | Không quản lý user session hay business UI |
| Supabase managed data layer | PostgreSQL cho job/result/trace, Auth khi cần multi-user và Storage cho input/output object nhỏ | Supabase Free | Không chạy inference và không chứa model weights |

Hai service giao tiếp qua một inference contract version hóa gồm `job_id`, image reference/bytes, question, choices, model revision và callback/result schema. Luồng mặc định là bất đồng bộ khi có cold start hoặc queue dài; demo đơn giản trên Lightning có thể dùng Gradio queue nhưng vẫn gọi cùng contract.

Đây là **microservice architecture có kiểm soát**, không phải microservice hóa mọi module. Prompt builder, image preprocessing, parser, calculator, evaluator và metrics nằm trong cùng package/runtime phù hợp; không thêm Redis, Kafka, Kubernetes, service mesh hoặc API gateway nếu chưa có yêu cầu đo được. Local development có thể chạy các boundary bằng Docker Compose hoặc cùng process qua adapter in-memory mà không thay đổi contract.

### 7.4. Web client

- Upload ảnh biểu đồ.
- Nhập câu hỏi và phương án trả lời nếu có.
- Nhận job ID và theo dõi trạng thái.
- Hiển thị đáp án, latency và thông tin inference cơ bản.

### 7.5. API và queue

- Dùng Gradio queue hoặc FastAPI để tạo request/job.
- Single-user/co-located demo có thể gửi ảnh trực tiếp hoặc dùng persistent volume; hosted split profile dùng Supabase Storage signed reference để không truyền object lớn qua nhiều service.
- Kiểm tra định dạng và kích thước ảnh.
- Chuẩn hóa request và tạo idempotency key.
- Ghi nhận job và gọi deployment adapter bằng local path, bytes hoặc URI tùy target.
- Cung cấp endpoint truy vấn trạng thái và kết quả.
- Không trực tiếp giữ model trong process API.

### 7.6. Job orchestration

- Gradio queue là đủ cho demo tương tác trên Lightning; FastAPI background worker hoặc queue của Modal dùng cho API.
- Job controller lưu `job_id`, input reference và correlation ID vào Supabase trên hosted profile; SQLite/JSONL giữ vai trò local/offline fallback.
- Worker cập nhật `processing`, `completed` hoặc `failed` và lưu raw output.
- Retry, timeout và stale-job recovery nằm trong application layer để không phụ thuộc provider.

### 7.7. VLM inference runtime

- Inference module cung cấp contract thống nhất và được đóng gói bằng Dockerfile hoặc environment lock của platform.
- vLLM được ưu tiên; Transformers handler là fallback nhưng không làm thay đổi API contract.
- Load model một lần khi endpoint khởi động.
- Warm-up trước khi nhận traffic.
- Tiền xử lý ảnh và xây dựng multimodal prompt.
- Thực hiện inference với cấu hình được version hóa.
- Ghi nhận inference latency, token count, RAM và VRAM.

### 7.8. Storage

- FinChart-Bench dưới 1 GB nên Supabase Storage hoặc persistent disk/volume đều đủ cho dataset và sample input của tháng thử nghiệm.
- Model hiện tại khoảng 7,1 GB; tổng dung lượng dự kiến cho model, dataset và artifacts là 10–15 GB.
- Khi `control-api` và `inference-service` chạy khác provider, Supabase Storage giữ input/output object nhỏ và truyền signed reference; không cần S3/Azure Blob.
- Model weights nằm trong Hugging Face cache, Lightning persistent disk hoặc Modal Volume; không tải model qua Supabase ở mỗi invocation.
- Có cleanup script để dọn ảnh tạm, cache không dùng và raw output cũ.

### 7.9. Result and trace store

- Lưu job status và kết quả.
- Lưu model version, prompt version và inference configuration.
- Lưu lỗi, số lần retry và latency breakdown.
- Supabase PostgreSQL là hosted job/result store đã chọn; SQLite/JSONL là local development và offline fallback.

### 7.10. Observability

- Request ID xuyên suốt toàn bộ pipeline.
- Structured logging.
- Metrics về queue, API, inference, GPU và free-credit consumption.
- Dashboard hoặc report tổng hợp kết quả benchmark.

### 7.11. Reproducible deployment

- Pin model revision, Python packages, CUDA/runtime compatibility và generation config.
- Version hóa Dockerfile hoặc environment spec, startup command, secrets template và smoke test.
- Với Azure/AWS hoặc IaaS, chọn một trong Terraform/OpenTofu, Pulumi hoặc provider-native Bicep/CDK/CloudFormation theo ma trận §7.2.
- Với Lightning/Modal, dùng platform config/Python app definition và script deploy idempotent vì platform không nhất thiết expose resource cho Terraform.
- Bắt buộc có `Makefile` hoặc `Taskfile.yml` làm workflow interface thống nhất, kể cả khi đã có Terraform.
- Teardown hoặc stop script là bắt buộc để không vượt free credit.

Ba lớp được phân biệt rõ:

1. **Infrastructure as Code:** Terraform/OpenTofu, Pulumi, Bicep hoặc CDK/CloudFormation tạo VM, network, identity, storage hoặc managed endpoint.
2. **Deployment/Environment as Code:** Dockerfile, dependency lock, Modal app definition, Lightning environment/config và startup command tái lập runtime.
3. **Workflow automation:** Makefile/Taskfile gọi setup, test, deploy, logs và stop theo cùng một giao diện.

Makefile không được gọi là IaC trong báo cáo. Với hosted platform không cho quản lý hạ tầng bên dưới, bằng chứng nghiệm thu thay thế là **Deployment as Code + workflow automation**.

### 7.12. Automation command contract

Interface tối thiểu:

```text
make setup              # cài dependencies
make doctor             # kiểm tra Python, CUDA, GPU, disk và secrets bắt buộc
make test               # unit tests
make smoke              # inference 5–10 sample
make benchmark          # chạy functional subset
make serve              # chạy Gradio/FastAPI local
make deploy             # deploy target đã chọn
make logs               # xem log target
make stop               # dừng GPU runtime
make clean              # chỉ dọn artifact/cache được khai báo an toàn
```

Recipe nên mỏng và gọi Python CLI bên dưới, ví dụ `python -m finchart.ops <command>`, để chạy nhất quán trên Windows và Linux. `Taskfile.yml` được chấp nhận thay Makefile nếu nhóm không muốn phụ thuộc GNU Make.

## 8. Công nghệ dự kiến

| Thành phần | Công nghệ dự kiến |
|---|---|
| Ngôn ngữ | Python |
| Notebook | Jupyter/Google Colab; Kaggle là fallback |
| VLM runtime | vLLM nếu model được hỗ trợ; Transformers handler là fallback |
| Architecture style | Hai microservice boundary: `control-api` và `inference-service`; managed data layer tách biệt |
| Backend/control plane | FastAPI/Gradio + Supabase PostgreSQL/Auth; SQLite/JSONL cho local/offline fallback |
| API/orchestration | Gradio queue hoặc FastAPI + background worker |
| Async queue | Queue tích hợp của Gradio/platform; Redis/SQS không thuộc must-have |
| Notification | Polling/callback nội bộ; SNS/Event Grid chỉ khi dùng cloud architecture |
| Object storage | Supabase Storage cho input/output nhỏ; persistent volume cho model cache; không cần S3/Blob |
| Container registry | Không bắt buộc; registry của platform/ECR/ACR nếu target cần container image |
| Inference compute | Lightning AI Free là primary; Modal Starter là fallback; Colab cho benchmark |
| Job store | Supabase PostgreSQL hosted; SQLite/JSONL local fallback |
| Cache | Model cache là bắt buộc; answer/result cache ngoài must-have |
| Metrics | Structured logs + report; platform metrics/CloudWatch/Azure Monitor nếu có |
| Demo UI | Gradio ưu tiên; Streamlit hoặc web client tối thiểu là fallback |
| Infrastructure as Code | Không bắt buộc cho stack đã chọn; OpenTofu/Pulumi/Bicep/CDK chỉ kích hoạt nếu chuyển sang IaaS/cloud resource |
| Deployment as Code | Dockerfile/environment lock + Modal/Lightning definition + Supabase migrations |
| Workflow automation | Makefile ưu tiên; `Taskfile.yml` là lựa chọn cross-platform tương đương |
| Đóng gói | Docker/Docker Compose hoặc platform environment spec |
| Load test | Locust hoặc k6 |

Model đã được chốt là `Qwen/Qwen2.5-VL-3B-Instruct`, fp16, cần khoảng 14,3 GB VRAM và 7,1 GB disk theo [`docs/model-feasibility.md`](docs/model-feasibility.md). Deployment target được chọn theo cổng ở §7.2–§7.3; thay target không được làm thay đổi prompt, parser, metric hoặc inference contract.

## 9. Kế hoạch thực hiện

### Sprint 1 — Feasibility và architecture validation

**Mục tiêu:** Xác nhận dataset, model và workload khả thi trước khi xây dựng hạ tầng.

**Công việc:**

- Khảo sát schema và phân bố dữ liệu FinChart-Bench.
- Xây dựng notebook EDA.
- Chạy VLM baseline trên tập con benchmark.
- Chuẩn hóa prompt, answer parser và metric.
- Xác nhận model và inference handler chạy được.
- Thiết kế schema job, input flow và trust boundary giữa UI, persistence và GPU runtime.
- Viết Architecture Decision Record so sánh Lightning, Modal, Colab và cloud-credit fallback.
- Thực hiện registration/access gate trong 48 giờ và ghi trạng thái không chứa secrets.
- Lưu raw prediction để tái sử dụng khi đánh giá.
- Chốt model, runtime, input/output schema và cấu hình baseline.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S1-A1 | `01_finchart_eda.ipynb` | Schema, sample image–question–answer, phân bố task và evaluation subset | Chạy lại được từ đầu và sinh data profile |
| S1-A2 | `02_vlm_baseline.ipynb` | Load model, multimodal prompt, inference, parse answer và evaluate | Sinh được câu trả lời thật trên functional subset |
| S1-A3 | `predictions-baseline.jsonl` | Sample ID, raw output, parsed answer, ground truth và status | Tính lại được metric mà không inference lại |
| S1-A4 | `model-feasibility.md` | Model/runtime, VRAM, license, container compatibility và hosting requirements | Có quyết định Go/Adjust/No-Go rõ ràng |
| S1-A5 | `architecture-v1.md` | Context diagram, sequence flow, trust boundary và failure points | Thể hiện rõ UI–queue–GPU runtime–persistence |
| S1-A6 | `adr/001-deployment-target.md` | Chốt Lightning + Modal + Supabase; Colab/Kaggle fallback; ghi Azure PAYG/AWS là deferred | Nêu rõ trade-off, free-credit limit, microservice boundary và fallback |
| S1-A7 | `schemas/inference-contract.json` | Request, response, job states và correlation fields | Dùng chung được cho notebook, API và hosted runtime |
| S1-A8 | `docs/platform-access.md` | Registration status, card requirement, credit, GPU quota, IaC option và quyết định | Có ít nhất một target `available` hoặc kích hoạt fallback có lý do; không chứa credential |

**Điều kiện hoàn thành:**

- Model chạy thành công trên ít nhất 200–500 sample.
- Có accuracy theo từng nhóm câu hỏi.
- Có bằng chứng inference handler hoạt động.
- Chốt được model duy nhất cho hai sprint tiếp theo.
- Chốt target hosting/IaC hoặc phê duyệt Makefile-first fallback dựa trên access evidence.

**Milestone Sprint 1:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M1.1 – Dataset Ready | Cuối tuần 1 | Tải, đọc và hiểu được FinChart-Bench; xác định schema, task và evaluation subset | Notebook EDA, data profile, danh sách sample hợp lệ |
| M1.2 – Baseline Running | Giữa tuần 2 | Một VLM chạy end-to-end từ ảnh + câu hỏi đến câu trả lời | Notebook inference, raw predictions và execution log |
| M1.3 – Feasibility Confirmed | Cuối tuần 2 | Có functional baseline; chốt model, runtime và hosted/IaC path hoặc Makefile-first fallback | Baseline report, platform-access matrix, ADR và architecture draft |

**Cổng Go/No-Go cuối Sprint 1:**

- **Go — Hosted/IaC:** Model chạy ổn định, target có GPU ≥16 GB, smoke test 10 sample pass và IaC/Deployment-as-Code path đã chốt.
- **Adjust — Makefile-first:** Không đăng ký được hosted target nhưng Colab/Kaggle GPU theo phiên còn dùng được; giữ model, bỏ hosted endpoint và tập trung reproducible workflow.
- **Adjust — Model:** Không có GPU 16 GB nhưng còn compute nhỏ hơn; chuyển model/quantization hoặc giảm image resolution bằng ADR.
- **No-Go:** Không có GPU target/session nào và model không thể chạy local/CPU trong thời gian cho phép; chuyển external inference API hoặc thu nhỏ đề tài.

### Sprint 2 — Core inference system

**Mục tiêu:** Chuyển prototype từ notebook thành hệ thống inference có cấu trúc.

**Công việc:**

- Tách inference code thành reusable module.
- Tạo deployment config cho target đã chọn và adapter tối thiểu cho một fallback.
- Tạo Makefile/Taskfile làm interface cho setup, doctor, test, smoke, benchmark, serve, deploy, logs, stop và clean.
- Không triển khai Terraform cho stack mặc định; nếu sau này chuyển sang Azure/AWS/IaaS bằng ADR, mới bổ sung IaC tool và gọi preview/plan, apply/deploy, destroy qua workflow interface.
- Version hóa Supabase migrations cho hosted job/result store; duy trì SQLite schema tương thích cho local/offline fallback.
- Xây dựng Gradio queue hoặc FastAPI API và upload ảnh trực tiếp.
- Thiết lập persistent model cache và deploy runtime lên Lightning hoặc Modal.
- Triển khai job lifecycle.
- Lưu result và inference trace.
- Thêm validation, timeout, retry và idempotency.
- Đóng gói inference runtime bằng Dockerfile hoặc environment lock của platform.
- Viết integration test cho luồng end-to-end.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S2-A1 | `Makefile`/`Taskfile.yml` + `infrastructure/` hoặc `deployment/` | Workflow contract, IaC/platform config, spending guard và fallback notes | `setup`, `doctor`, `smoke`, `deploy`, `logs` và `stop` chạy đúng |
| S2-A2 | `supabase/migrations/` + local schema | Supabase schema/migrations cho hosted flow và SQLite-compatible fallback | Tạo được job store từ đầu trên môi trường sạch ở cả hosted và local profile |
| S2-A3 | `inference/` | Dockerfile/environment lock, handler, preprocessing, model config và health check | Runtime khởi động và trả response đúng contract |
| S2-A4 | `app/` | UI/API, queue, submit logic và job controller | Job chuyển đúng qua các trạng thái |
| S2-A5 | `deployment/adapters/` | Adapter cho Lightning hoặc Modal và một fallback documented | Đổi target không làm đổi inference contract |
| S2-A6 | `api/openapi.yaml` hoặc API collection | Upload flow, create job, get status và get result | Chạy được toàn bộ flow bằng API client |
| S2-A7 | `tests/integration/` | Happy path và duplicate/idempotency test | Tạo được một job hoàn chỉnh trên hosted target hoặc approved session fallback |
| S2-A8 | `deployment-guide.md` | Prerequisite, variables, secrets, deploy, smoke test và stop | Thành viên khác có thể triển khai theo tài liệu |

**Điều kiện hoàn thành:**

- Client upload ảnh, gửi request và nhận job ID ngay.
- Worker xử lý job và lưu kết quả thành công.
- Có thể truy vấn trạng thái và kết quả qua API.
- Request trùng không tạo inference ngoài ý muốn.
- Thành viên khác có thể chạy workflow chuẩn mà không phải nhớ câu lệnh riêng của platform.

**Milestone Sprint 2:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M2.1 – Inference Module Ready | Giữa tuần 3 | Code inference được tách khỏi notebook, có interface và configuration rõ ràng | Python module, unit test và CLI inference |
| M2.2 – Deployment Foundation Ready | Cuối tuần 3 | Execution target cấp được GPU, model cache tồn tại và `make deploy`/`make benchmark` chạy được | Automation log, GPU/VRAM evidence và endpoint/share link hoặc session evidence |
| M2.3 – Inference Flow Completed | Giữa tuần 4 | UI/API hoặc session runner tạo job, GPU runtime xử lý và persistence nhận kết quả | API collection/runner log và end-to-end demo |
| M2.4 – Core System Integrated | Cuối tuần 4 | Lưu được result/trace; validation, timeout, retry và idempotency hoạt động | Integration test, job records và deployment documentation |

**Cổng Go/No-Go cuối Sprint 2:**

- **Go:** Luồng `upload → create job → hosted GPU inference → persist result` chạy ổn định và có integration test.
- **Adjust:** Job completion hoặc persistence chưa ổn định; ưu tiên hoàn thiện job lifecycle, cắt UI nâng cao và autoscaling nếu cần.
- **No-Go:** Core inference flow chưa chạy end-to-end; Sprint 3 chỉ tập trung hoàn thiện luồng lõi, không triển khai batching hoặc các tính năng mở rộng.

### Sprint 3 — Optimization, reliability và demo

**Mục tiêu:** Đánh giá đặc tính triển khai và hoàn thiện demo.

**Công việc:**

- Hoàn thiện Makefile/Taskfile cho setup/deploy/update/restart/logs/stop của target đã chọn.
- Nếu có IaC, thêm các target `infra-plan`/`infra-preview`, `infra-apply` và `infra-destroy` với guard chống chạy nhầm environment.
- Tối ưu cấu hình inference chỉ khi cần để hệ thống chạy ổn định.
- Thu thập metrics và xây dựng dashboard/report.
- Chạy smoke/concurrency test ở quy mô nhỏ.
- Failure test với invalid payload, inference failure, worker restart hoặc hết quota.
- Đo chi phí ước tính hoặc thực tế ở mức tổng quan.
- Hoàn thiện deployment variables, outputs, spending guard và teardown instructions.
- Kiểm tra corrupted image, oversized request và timeout.
- Hoàn thiện UI demo, tài liệu và báo cáo.

**Artifact bắt buộc:**

| ID | Artifact | Nội dung tối thiểu | Tiêu chí nghiệm thu |
|---|---|---|---|
| S3-A1 | Automation and deployment evidence | Makefile/Taskfile, config cuối, endpoint/share link, GPU và dependency versions | Môi trường sạch có thể deploy lại bằng workflow chuẩn |
| S3-A2 | Stop/teardown evidence | Stop script, cleanup checklist và tài nguyên còn lưu | Chứng minh có thể dừng GPU trước khi phát sinh chi phí |
| S3-A3 | `functional-benchmark.md` | Kết quả trên FinChart subset, job completion rate và sample outputs | Chứng minh workload thực chạy qua hosted pipeline |
| S3-A4 | `reliability-test.md` | Invalid input, inference failure, worker restart và idempotency | Mỗi lỗi tạo đúng final state và có trace |
| S3-A5 | `hosting-cost.md` | Free tier/credit assumptions, usage thực tế và spending guard | Tổng chi phí bắt buộc bằng 0 trong tháng thử nghiệm |
| S3-A6 | `observability.md` | Logs/metrics, correlation ID, GPU usage và troubleshooting flow | Truy vết được một job từ submit đến result |
| S3-A7 | `architecture-final.md` | Deployment, sequence, security boundary và ADR summary | Khớp với target và config đã triển khai |
| S3-A8 | `README.md` | Setup, build/cache, deploy, smoke test, stop và fallback | Người khác có thể tái lập theo hướng dẫn |
| S3-A9 | Demo artifact | UI/API demo và video hoặc script trình diễn | Upload chart và nhận answer end-to-end |
| S3-A10 | Final technical report | Bối cảnh, kiến trúc, triển khai, kiểm thử, limitation và future work | Đủ làm tài liệu nghiệm thu cuối dự án |

**Milestone Sprint 3:**

| Milestone | Thời điểm | Kết quả cần đạt | Bằng chứng hoàn thành |
|---|---|---|---|
| M3.1 – Observability Ready | Giữa tuần 5 | Theo dõi được job state, queue, error rate, GPU và free-credit usage | Platform dashboard hoặc structured benchmark logs |
| M3.2 – Deployment Reproducible | Cuối tuần 5 | Environment và deployment có thể tạo lại bằng IaC hoặc Deployment as Code + Makefile/Taskfile | Automation log, deployment checklist và cost estimate |
| M3.3 – Reliability Validated | Giữa tuần 6 | Hoàn thành functional/concurrency test và các failure scenario chính | Test report, recovery log và test evidence |
| M3.4 – Final Release | Cuối tuần 6 | Hosted demo hoặc approved session-based fallback và báo cáo hoàn chỉnh | Tagged release, README, execution evidence/demo video và final report |

**Cổng nghiệm thu cuối Sprint 3:**

- Hệ thống chạy end-to-end trên hosted target hoặc approved session-based fallback theo deployment guide.
- Có bằng chứng về functional quality, deployment reproducibility, resource inventory, cost và reliability cơ bản.
- Có bằng chứng hệ thống xử lý request trùng, inference failure và callback failure đúng trạng thái.
- Có kết luận rõ về deployment architecture được chọn và trade-off của quyết định đó.

### Tổng hợp milestone toàn dự án

| Tuần | Milestone chính | Artifact bắt buộc |
|---|---|---|
| Tuần 1 | Dataset Ready | EDA notebook và data profile |
| Tuần 2 | Feasibility Confirmed | Baseline notebook, prediction file, platform-access matrix và model/target decision |
| Tuần 3 | Deployment Foundation Ready | Makefile/Taskfile, deployment config, GPU target hoặc session fallback evidence |
| Tuần 4 | Core System Integrated | Hosted/session inference flow, persistence và reliability controls |
| Tuần 5 | Deployment Reproducible | Deploy/stop workflow, metrics và free-credit report |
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
- Free credit đã dùng/còn lại, GPU-hours và storage consumption.
- Chi phí idle, thời gian cold start và khả năng scale-to-zero/stop của target.
- Xác nhận hóa đơn thực tế bằng 0 trong tháng thử nghiệm hoặc giải thích phần credit đã tiêu thụ.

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
7. Chạy lại một functional subset sau khi recreate environment hoặc redeploy hạ tầng.
8. Kiểm tra cache với cùng ảnh và cùng câu hỏi.
9. Restart/thu hồi free GPU runtime và xác nhận hệ thống phục hồi được.
10. Chạm spending guard hoặc mô phỏng hết free quota và xác nhận không phát sinh charge ngoài ý muốn.
11. Chạy cùng contract test qua local adapter và Modal/Lightning adapter; schema request/result phải tương thích.
12. Làm hết hạn hoặc thu hồi signed object reference và xác nhận job chuyển đúng failure state, không lộ Supabase service-role secret.
13. Persist prediction/trace rồi đánh giá lại với FinChart ground truth; kết quả phải truy ngược được tới model, prompt và generation config.

## 12. Kết quả kỳ vọng

- Một hệ thống VLM inference được host trên target miễn phí/free-credit; nếu registration/quota đều fail, một session-based inference workflow có bằng chứng fallback.
- Một workflow thống nhất bằng Makefile/Taskfile; Terraform/OpenTofu, Pulumi, Bicep hoặc CDK/CloudFormation được bổ sung nếu target expose infrastructure resource.
- Một pipeline benchmark có khả năng tái lập.
- Một báo cáo functional benchmark và trạng thái job end-to-end.
- Một báo cáo resource inventory, free-credit usage và chi phí thực tế.
- Cơ chế quản lý job, retry, idempotency, caching và trace.
- Báo cáo phân tích sự đánh đổi giữa chất lượng và hiệu năng.
- Demo hosted cho phép upload biểu đồ và đặt câu hỏi; ở Makefile-first fallback, demo chạy theo phiên và có execution evidence/video.

## 13. Giá trị học tập và kỹ năng đạt được

### AI và Deep Learning

- Kiến trúc và cách vận hành của Vision-Language Model.
- Multimodal preprocessing và prompting.
- Quantization và inference optimization.
- Đánh giá mô hình multimodal.

### AI Engineering

- Model lifecycle và GPU worker.
- API/queue, hosted GPU runtime và platform adapter.
- Caching, retry, timeout và idempotency.
- Experiment configuration và model versioning.
- Observability và functional/concurrency testing.
- Containerization/environment lock và portability giữa các hosting target.
- Quản lý free tier/free credit, cold start và lifecycle của GPU runtime.
- Infrastructure as Code chỉ khi target cloud được kích hoạt.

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
| Không đăng ký/xác minh được platform | Không có hosted target | Hoàn thành access gate trong 48 giờ, thử nhiều target hợp lệ và kích hoạt Makefile-first fallback bằng ADR |
| Free GPU không được cấp hoặc quota thay đổi | Không chạy được demo đúng lịch | Giữ thứ tự fallback Lightning → Modal → Colab/Kaggle; chỉ mở lại Azure/AWS bằng ADR khi có sponsored credit và GPU quota; quay video demo khi target đang sẵn sàng |
| Runtime free bị restart/thu hồi | Mất model cache hoặc job đang chạy | Persistent volume, startup script idempotent, stale-job recovery và checkpoint output |
| Free credit bị dùng hết | Demo dừng hoặc phát sinh phí | Spending cap, cảnh báo usage, scale-to-zero/stop script và không bật auto-reload trả phí |
| Dependency không tương thích target | Runtime không khởi động | Pin version, smoke test 10 sample và Transformers fallback nếu vLLM không chạy |
| Automation command chạy nhầm target hoặc xóa nhầm dữ liệu | Gián đoạn demo hoặc mất artifact | Tách environment rõ ràng, dry-run cho thao tác hạ tầng, xác nhận target tuyệt đối và không để `clean` xóa model/data mặc định |
| Dataset không phù hợp toàn bộ use case | Benchmark thiếu đại diện | Dùng benchmark subset có kiểm soát và mô tả limitation |

## 15. Tiêu chí thành công

Đề tài được xem là hoàn thành khi:

1. Một VLM có thể trả lời câu hỏi trên FinChart-Bench qua hosted target; nếu access gate chứng minh không có target hợp lệ, inference thật phải chạy được theo phiên qua workflow fallback.
2. Hệ thống có queue/job lifecycle phù hợp và lưu được kết quả cùng inference trace.
3. Có cơ chế validation, timeout, retry và idempotency hoạt động.
4. Có một IaC tool phù hợp khi target expose resource; nếu không, có Deployment as Code cùng Makefile/Taskfile để setup, deploy, restart, logs, stop và cleanup.
5. Báo cáo được functional accuracy, job completion, platform-access result, resource inventory, free-credit usage và chi phí thực tế.
6. Có ít nhất một failure-recovery scenario được kiểm chứng.
7. Có tài liệu deploy/teardown hoặc recreate-session và demo end-to-end có thể tái lập qua workflow chuẩn.
8. Tổng chi phí bắt buộc trong một tháng thử nghiệm là 0; không yêu cầu uptime 24/7.
9. `control-api` và `inference-service` tuân theo cùng một versioned contract trên local và ít nhất một hosted GPU target.

## 16. Tóm tắt đề xuất

Đề tài xây dựng hạ tầng triển khai có thể tái lập cho VLM hỏi đáp biểu đồ tài chính mà không khóa vào một cloud provider. FinChart-Bench được dùng làm functional workload và ground truth end-to-end. Stack zero-budget đã chốt gồm Lightning AI Free cho GPU Studio, Modal Starter cho serverless GPU fallback/API, Supabase Free cho PostgreSQL/Auth/Storage và Colab/Kaggle cho benchmark theo phiên; Azure Pay-As-You-Go không được kích hoạt. Kiến trúc áp dụng pattern microservice tối giản với hai deployable boundary là `control-api` và `inference-service`, trong khi parser, preprocessing, calculator và evaluator vẫn là module nội bộ. Dockerfile/environment config, Modal/Lightning definition, Supabase migrations và Makefile/Taskfile cung cấp Deployment/Environment as Code cùng workflow tái lập; Terraform chỉ được bổ sung nếu sau này chuyển sang target expose hạ tầng. Nếu mọi hosted GPU target đều fail, scope chuyển minh bạch sang session-based Reproducible Inference Workflow. Kết quả cuối cùng là hosted proof-of-architecture hoặc fallback có execution evidence, hoàn thành trong 6 tuần với chi phí bắt buộc bằng 0 trong tháng thử nghiệm.

## 17. Tài liệu kiến trúc tham khảo

- [Lightning AI pricing](https://lightning.ai/pricing)
- [Lightning AI — Host demos](https://lightning.ai/docs/overview/host-web-apps/host-demos)
- [Lightning AI — Account creation](https://lightning.ai/docs/platform/overview/faq/create-account)
- [Modal pricing](https://modal.com/pricing)
- [Modal GPU support](https://modal.com/docs/guide/gpu)
- [Modal Workspaces](https://modal.com/docs/guide/workspaces)
- [Supabase pricing](https://supabase.com/pricing)
- [Supabase Storage](https://supabase.com/docs/guides/storage)
- [Google Colab FAQ and resource limits](https://research.google.com/colaboratory/faq.html)
- [Kaggle Notebooks documentation](https://www.kaggle.com/docs/notebooks)
- [Azure Free Account](https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account)
- [Azure for Students](https://azure.microsoft.com/en-us/free/students/)
- [Hugging Face ZeroGPU](https://huggingface.co/docs/hub/en/spaces-zerogpu)
- [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/)
- [AWS Free Tier](https://aws.amazon.com/free/)
- [OpenTofu](https://opentofu.org/)
- [Pulumi Infrastructure as Code](https://www.pulumi.com/docs/iac/)
- [Azure Bicep overview](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/overview)
- [AWS CDK](https://aws.amazon.com/documentation-overview/cdk/)
- [Ansible architecture](https://docs.ansible.com/projects/ansible/latest/dev_guide/overview_architecture.html)
- [Packer](https://developer.hashicorp.com/packer/docs)
- [Crossplane](https://docs.crossplane.io/latest/whats-crossplane/)
- [Kustomize](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/)
- [Amazon SageMaker Asynchronous Inference](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference.html) — optional cloud fallback
