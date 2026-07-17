# Sprint 2 — Implementation Guide

## Core Inference System (Tuần 3–4)

> **Mục tiêu sprint:** Đưa `finchart/engine.py` của Sprint 1 lên AWS mà **không sửa một dòng logic inference nào**. Cuối sprint, luồng `upload S3 → Supabase job → SageMaker Async → SNS → Lambda → Supabase result` chạy được và có integration test.
>
> **Nguyên tắc:** Nếu bạn thấy mình đang sửa prompt hay parser trong Sprint 2, bạn đang làm sai. Sprint 2 là bài toán hạ tầng, không phải bài toán ML.

---

## 0. Bản đồ artifact

| ID | Đường dẫn | Task | Nghiệm thu |
|---|---|---|---|
| S2-A2 | `supabase/migrations/` | T1 | Migration apply được trên project dev |
| S2-A1 | `infrastructure/` | T2, T5, T7 | `terraform validate` + `plan` sạch |
| S2-A3 | `inference/` | T3 | Container build được, trả đúng contract |
| S2-A4 | `lambdas/submit-job/` | T6 | Job `pending` → `submitted` |
| S2-A5 | `lambdas/result-handler/` | T6 | Job → `completed`/`failed` đúng |
| S2-A6 | `api/openapi.yaml` | T8 | Chạy trọn flow bằng API client |
| S2-A7 | `tests/integration/` | T9 | Tạo được một job hoàn chỉnh trên cloud |
| S2-A8 | `docs/deployment-guide.md` | T10 | Người khác deploy theo tài liệu được |

---

## 1. Đầu vào từ Sprint 1

Điền bảng này **trước khi** gõ dòng Terraform đầu tiên. Nếu còn ô trống, quay lại Sprint 1.

| Giá trị | Lấy từ | Điền vào đâu |
|---|---|---|
| `engine.load_seconds` = ___ | S1 T4 | `container_startup_health_check_timeout_in_seconds` |
| `max_pixels` = ___ | S1 T2 | `finchart/config.py` |
| VRAM peak = ___ GB | S1 T4 | Xác nhận g5.2xlarge đủ |
| vLLM version = ___ | S1 T1 | `inference/Dockerfile` |
| Model size trên đĩa = ___ GB | `du -sh ~/.cache/huggingface/hub/models--Qwen*` | `volume_size_in_gb`, download timeout |
| Latency p95 = ___ ms | S1 T4 | `InvocationTimeoutSeconds` |
| Model revision = ___ | S1 T5 | Lệnh `aws s3 sync` |

**Công thức tính timeout — dùng đúng, đừng đoán:**

```
container_startup_health_check_timeout_in_seconds
    = (load_seconds local × 2)  +  warmup  +  600s biên an toàn
    → làm tròn lên 900s. Tối đa cho phép: 3600.

model_data_download_timeout_in_seconds
    = model_size_GB × 60s   (giả định ~17 MB/s pessimistic S3→EC2)
    → 16GB ≈ 960s. Đặt 1200.

volume_size_in_gb
    = model_size_GB × 2 + 20
    → 16GB model ≈ 52. Đặt 100 cho thoải mái, EBS rẻ.

InvocationTimeoutSeconds
    = latency_p95 × 3, tối thiểu 300
    → đặt 900.
```

> **Nếu quên `container_startup_health_check_timeout_in_seconds`:** SageMaker mặc định fail health check sau 8 phút. vLLM load 7B từ S3 lâu hơn thế. Endpoint sẽ vào trạng thái `Failed`, và bạn sẽ mất nửa ngày đọc CloudWatch để hiểu tại sao. Đây là lỗi số một của sprint này.

---

## 2. Kiến trúc Sprint 2 xây

```
Client ──POST /jobs──► Lambda: create-job ──► Supabase (RPC create_job)
   │                          │
   │  ◄──── job_id + presigned PUT ────┘
   │
   └──PUT──► S3 artifacts/uploads/{job_id}.png
                  │  ObjectCreated event (prefix filter)
                  ▼
            Lambda: submit-job ──► S3 payloads/{job_id}.json
                  │                       │
                  │  invoke_endpoint_async(InferenceId=job_id)
                  ▼                       ▼
            Supabase: submitted    SageMaker Async Endpoint
                                          │  (vLLM container)
                                          ▼
                                   S3 outputs/*.out
                                          │
                                          ▼
                                   SNS success | error
                                          │
                                          ▼
                                 Lambda: result-handler ──► Supabase: completed|failed
                                                                    │
Client ◄──── Supabase Realtime (RLS: chỉ job của mình) ─────────────┘
```

**Ba quyết định đóng cột cả sprint:**

1. **`InferenceId = job_id`.** SNS trả lại đúng giá trị này. Result Lambda map thẳng, không cần bảng phụ, không có race.
2. **Lambda chỉ dùng stdlib.** Xác thực Supabase JWT bằng cách gọi `/auth/v1/user`, không verify crypto tại chỗ. Hệ quả: không cần Docker để build Lambda, `archive_file` là đủ, chạy được trên Windows. Chi tiết ở T6.
3. **Model nạp từ S3 dạng không nén.** Image ~10GB (chỉ vLLM + CUDA), model 16GB nằm riêng ở S3. Sửa code không phải push lại 26GB.

---

## 3. T1 — Supabase schema và migrations (S2-A2)

### 3.1. Khởi tạo

```bash
npm install -g supabase
supabase login
cd /c/workspace/vlm-fintech
supabase init
supabase link --project-ref <project-ref>    # lấy ở Dashboard → Settings → General
```

### 3.2. Migration 1 — schema

```bash
supabase migration new create_jobs_table
```

**File: `supabase/migrations/<timestamp>_create_jobs_table.sql`**

```sql
-- =====================================================================
-- Bảng jobs: nguồn sự thật duy nhất cho vòng đời job.
-- AWS ghi vào bảng này (service role). Client chỉ đọc (RLS).
-- =====================================================================

create type job_status as enum ('pending', 'submitted', 'processing', 'completed', 'failed');
create type question_type as enum ('true_false', 'multiple_choice', 'qa');

create table public.jobs (
    id                  uuid primary key default gen_random_uuid(),
    user_id             uuid not null references auth.users(id) on delete cascade,

    -- Idempotency. Công thức khớp finchart/contract.py:idempotency_key().
    idempotency_key     text not null,

    status              job_status not null default 'pending',

    -- Input
    image_sha256        text not null check (image_sha256 ~ '^[a-f0-9]{64}$'),
    image_content_type  text not null,
    image_bytes         integer not null check (image_bytes > 0 and image_bytes <= 10485760),
    image_s3_key        text,
    question            text not null check (char_length(question) between 1 and 2000),
    question_type       question_type not null,
    choices             jsonb,

    -- Correlation. inference_id BẰNG id — ta truyền id làm InferenceId cho SageMaker.
    -- Vẫn để cột riêng để chứng minh trace, và để đổi chiến lược sau này mà không phá schema.
    inference_id        text,
    input_s3_uri        text,
    output_s3_uri       text,

    -- Kết quả
    raw_output          text,
    parsed_answer       text,
    parse_status        text check (parse_status in ('ok', 'recovered', 'unparseable')),

    -- Trace
    model_version       text not null,
    prompt_version      text not null,
    parser_version      text,
    engine_config       jsonb,
    generation_config   jsonb,
    prompt_tokens       integer,
    output_tokens       integer,
    finish_reason       text,
    timings_ms          jsonb,

    -- Lỗi
    error_code          text,
    error_message       text,
    retry_count         integer not null default 0,

    created_at          timestamptz not null default now(),
    submitted_at        timestamptz,
    completed_at        timestamptz,

    -- multiple_choice thì bắt buộc có choices. DB là chốt chặn cuối, không tin client.
    constraint choices_required_for_mc check (
        question_type <> 'multiple_choice'
        or (choices is not null and jsonb_array_length(choices) between 2 and 8)
    ),
    -- Trạng thái cuối phải có dấu thời gian.
    constraint terminal_has_completed_at check (
        status not in ('completed', 'failed') or completed_at is not null
    ),
    -- failed thì phải nói được vì sao. Chống việc job chết âm thầm.
    constraint failed_has_error check (
        status <> 'failed' or error_code is not null
    )
);

-- Idempotency là ràng buộc UNIQUE thật, không phải kiểm tra ở tầng ứng dụng.
-- Hai Lambda chạy đồng thời cùng key -> Postgres cho đúng một cái thắng.
create unique index jobs_idempotency_key_uniq on public.jobs (idempotency_key);

create index jobs_user_created_idx  on public.jobs (user_id, created_at desc);
create index jobs_status_idx        on public.jobs (status) where status in ('pending', 'submitted', 'processing');
create index jobs_inference_id_idx  on public.jobs (inference_id);
create index jobs_image_sha_idx     on public.jobs (image_sha256);
```

### 3.3. Migration 2 — state machine cưỡng chế ở DB

```bash
supabase migration new enforce_job_transitions
```

```sql
-- =====================================================================
-- State machine là bất biến của hệ thống, nên nó phải sống ở DB.
-- Lambda có thể có bug, retry, gọi trùng. Bảng này thì không được sai.
-- =====================================================================

create or replace function public.enforce_job_transition()
returns trigger
language plpgsql
as $$
declare
    allowed job_status[];
begin
    -- Update không đổi status (ví dụ chỉ ghi thêm trace) thì luôn cho qua.
    if new.status = old.status then
        return new;
    end if;

    allowed := case old.status
        when 'pending'    then array['submitted', 'failed']::job_status[]
        when 'submitted'  then array['processing', 'completed', 'failed']::job_status[]
        when 'processing' then array['completed', 'failed']::job_status[]
        else array[]::job_status[]          -- completed/failed là chốt cuối
    end;

    if not (new.status = any(allowed)) then
        raise exception
            'Chuyển trạng thái không hợp lệ: % -> % (job %)', old.status, new.status, old.id
            using errcode = 'check_violation';
    end if;

    if new.status = 'submitted' and new.submitted_at is null then
        new.submitted_at := now();
    end if;
    if new.status in ('completed', 'failed') and new.completed_at is null then
        new.completed_at := now();
    end if;

    return new;
end;
$$;

create trigger jobs_enforce_transition
    before update on public.jobs
    for each row execute function public.enforce_job_transition();
```

> **Vì sao trigger, không phải kiểm tra trong Lambda:** SNS giao tin **at-least-once**. Result Lambda sẽ bị gọi hai lần cho cùng một job, sớm hay muộn. Với trigger, `completed → completed` là no-op vô hại (cùng status → return sớm), còn `completed → processing` bị chặn cứng. Không Lambda nào có thể lỡ tay đưa một job đã xong quay lại chạy. Đây là bằng chứng trực tiếp cho tiêu chí "correctness của luồng phân tán".

### 3.4. Migration 3 — RLS

```bash
supabase migration new jobs_rls
```

```sql
alter table public.jobs enable row level security;

-- Client CHỈ đọc job của chính mình. Không có policy insert/update/delete
-- => client không thể ghi. Mọi ghi đều qua service role (Lambda) hoặc RPC.
create policy "jobs_select_own"
    on public.jobs for select
    to authenticated
    using (auth.uid() = user_id);

-- Realtime: client subscribe để nhận kết quả, không cần polling.
alter publication supabase_realtime add table public.jobs;
```

> **Kiểm tra RLS bằng phản chứng.** Đừng chỉ test "user thấy job của mình". Test cả "user A **không** thấy job của user B". Test thứ hai mới là test thật. Có ở T9.

### 3.5. Migration 4 — RPC tạo job (nơi idempotency thực sự xảy ra)

```bash
supabase migration new create_job_rpc
```

```sql
-- =====================================================================
-- Insert idempotent, atomic. Trả về job dù mới tạo hay đã tồn tại.
-- Lambda gọi hàm này thay vì tự làm SELECT-rồi-INSERT (có race).
-- =====================================================================

create or replace function public.create_job(
    p_user_id            uuid,
    p_idempotency_key    text,
    p_image_sha256       text,
    p_image_content_type text,
    p_image_bytes        integer,
    p_question           text,
    p_question_type      question_type,
    p_choices            jsonb,
    p_model_version      text,
    p_prompt_version     text
)
returns table (job_id uuid, job_status_out job_status, is_duplicate boolean)
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id     uuid;
    v_status job_status;
begin
    insert into public.jobs (
        user_id, idempotency_key, image_sha256, image_content_type, image_bytes,
        question, question_type, choices, model_version, prompt_version
    )
    values (
        p_user_id, p_idempotency_key, p_image_sha256, p_image_content_type, p_image_bytes,
        p_question, p_question_type, p_choices, p_model_version, p_prompt_version
    )
    on conflict (idempotency_key) do nothing
    returning id, status into v_id, v_status;

    if v_id is not null then
        return query select v_id, v_status, false;
    else
        -- Đã có job trùng key: trả về nó, KHÔNG tạo inference mới.
        return query
            select j.id, j.status, true
            from public.jobs j
            where j.idempotency_key = p_idempotency_key;
    end if;
end;
$$;

-- Chỉ service role gọi được. Client không được tự tạo job.
revoke all on function public.create_job from public, anon, authenticated;
grant execute on function public.create_job to service_role;
```

> `security definer` + `set search_path = public` là bắt buộc. Thiếu `search_path`, hàm definer là một lỗ hổng leo thang quyền quen thuộc của Postgres.

### 3.6. Apply

```bash
supabase db push --dry-run     # đọc kỹ trước
supabase db push
supabase migration list        # local và remote phải khớp
```

**Nghiệm thu T1 (S2-A2):**

```sql
-- Chạy trong Supabase SQL Editor
-- 1. Terminal state không quay đầu được
insert into jobs (user_id, idempotency_key, image_sha256, image_content_type,
                  image_bytes, question, question_type, model_version, prompt_version)
values ((select id from auth.users limit 1), 'test-key-1', repeat('a',64), 'image/png',
        1000, 'test?', 'qa', 'test', 'v1');

update jobs set status='submitted' where idempotency_key='test-key-1';       -- OK
update jobs set status='completed', completed_at=now() where idempotency_key='test-key-1'; -- OK
update jobs set status='processing' where idempotency_key='test-key-1';      -- PHẢI LỖI

-- 2. Idempotency
select * from create_job((select id from auth.users limit 1), 'test-key-2', repeat('b',64),
                         'image/png', 1000, 'q?', 'qa', null, 'test', 'v1');  -- is_duplicate=false
select * from create_job((select id from auth.users limit 1), 'test-key-2', repeat('b',64),
                         'image/png', 1000, 'q?', 'qa', null, 'test', 'v1');  -- is_duplicate=true, CÙNG job_id

-- 3. failed bắt buộc có error_code
update jobs set status='failed', completed_at=now() where idempotency_key='test-key-2'; -- PHẢI LỖI

delete from jobs where idempotency_key like 'test-key-%';
```

Cả ba dòng "PHẢI LỖI" mà không lỗi → schema chưa xong.

---

## 4. T2 — Terraform foundation

### 4.1. Remote state trước tiên

State cục bộ trong dự án cloud là tự chuốc rắc rối. Dựng backend trước, một lần, bằng tay.

**File: `infrastructure/bootstrap/main.tf`**

```hcl
# Chạy MỘT LẦN, state để local, commit vào repo. Đây là con gà đẻ trứng.
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.70" }
  }
}

provider "aws" { region = var.aws_region }

variable "aws_region"   { type = string, default = "ap-southeast-1" }
variable "project_name" { type = string, default = "finchart-vlm" }

resource "random_id" "suffix" { byte_length = 4 }

resource "aws_s3_bucket" "tfstate" {
  bucket        = "${var.project_name}-tfstate-${random_id.suffix.hex}"
  force_destroy = false
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "backend_config" {
  value = <<-EOT
    Dán vào infrastructure/providers.tf:

    backend "s3" {
      bucket       = "${aws_s3_bucket.tfstate.id}"
      key          = "finchart-vlm/terraform.tfstate"
      region       = "${var.aws_region}"
      encrypt      = true
      use_lockfile = true
    }
  EOT
}
```

```bash
cd infrastructure/bootstrap && terraform init && terraform apply
```

> `use_lockfile = true` là cơ chế khóa state bằng S3 native (AWS provider ≥ 5.70 / Terraform ≥ 1.10), thay cho DynamoDB lock table đời cũ. Một người làm thì khóa ít quan trọng, nhưng bật vẫn hơn — nó cứu bạn khỏi việc CI và máy local apply chồng nhau ở Sprint 3.

### 4.2. Providers và variables

**File: `infrastructure/providers.tf`**

```hcl
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws     = { source = "hashicorp/aws",     version = "~> 5.70" }
    archive = { source = "hashicorp/archive", version = "~> 2.6" }
    random  = { source = "hashicorp/random",  version = "~> 3.6" }
  }

  backend "s3" {
    bucket       = "finchart-vlm-tfstate-XXXXXXXX"   # <-- output từ bootstrap
    key          = "finchart-vlm/terraform.tfstate"
    region       = "ap-southeast-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
      # Tag này là cách bạn tìm ra thứ đang đốt tiền ở Sprint 3.
      CostCenter  = var.project_name
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
```

**File: `infrastructure/variables.tf`**

```hcl
variable "aws_region" {
  type        = string
  default     = "ap-southeast-1"
  description = "Cần có ml.g5 cho async inference. ap-southeast-1 và us-east-1 đều có; us-east-1 thường rẻ hơn."
}

variable "project_name" { type = string, default = "finchart-vlm" }
variable "environment"  { type = string, default = "dev" }

# ---- Model ----
variable "model_s3_prefix" {
  type        = string
  default     = "models/qwen2.5-vl-7b-instruct/"
  description = "Prefix trong bucket models. BẮT BUỘC kết thúc bằng / khi s3_data_type = S3Prefix."
  validation {
    condition     = endswith(var.model_s3_prefix, "/")
    error_message = "model_s3_prefix phải kết thúc bằng '/'."
  }
}

variable "model_version"  { type = string, default = "qwen2.5-vl-7b-instruct" }
variable "prompt_version" { type = string, default = "v1" }

# ---- Inference compute ----
variable "instance_type" { type = string, default = "ml.g5.2xlarge" }

variable "container_startup_health_check_timeout_in_seconds" {
  type        = number
  default     = 900
  description = "Mặc định của SageMaker là 480s và vLLM load 7B KHÔNG kịp. Tính từ load_seconds đo ở Sprint 1."
  validation {
    condition     = var.container_startup_health_check_timeout_in_seconds >= 600
    error_message = "Dưới 600s gần như chắc chắn fail với VLM 7B. Xem Sprint 1 T4."
  }
}

variable "model_data_download_timeout_in_seconds" { type = number, default = 1200 }
variable "volume_size_in_gb"                      { type = number, default = 100 }
variable "invocation_timeout_seconds"             { type = number, default = 900 }

variable "max_concurrent_invocations_per_instance" {
  type        = number
  default     = 1
  description = "1 vì vLLM LLM class không thread-safe và ta serialize bằng lock (ADR-001). Nâng lên chỉ sau khi chuyển AsyncLLMEngine."
}

variable "max_instance_count" { type = number, default = 1 }

# ---- Supabase ----
variable "supabase_url" {
  type        = string
  description = "https://<ref>.supabase.co"
}

variable "supabase_service_role_key" {
  type        = string
  sensitive   = true
  description = "Dashboard → Settings → API. KHÔNG commit. Truyền qua TF_VAR_supabase_service_role_key."
}

variable "supabase_anon_key" {
  type        = string
  sensitive   = true
  description = "Cần cho create-job gọi /auth/v1/user khi xác thực JWT của client."
}

# ---- Lifecycle ----
variable "artifact_retention_days" { type = number, default = 30 }
```

**File: `infrastructure/terraform.tfvars.example`**

```hcl
aws_region   = "ap-southeast-1"
project_name = "finchart-vlm"
environment  = "dev"
supabase_url = "https://xxxxxxxxxxxx.supabase.co"

# KHÔNG đặt key ở đây. Xuất ra biến môi trường:
#   export TF_VAR_supabase_service_role_key="eyJ..."
#   export TF_VAR_supabase_anon_key="eyJ..."
```

Thêm vào `.gitignore`: `infrastructure/terraform.tfvars`, `infrastructure/.terraform/`, `*.tfstate*`.

### 4.3. Module storage

**File: `infrastructure/modules/storage/main.tf`**

```hcl
variable "project_name"            { type = string }
variable "environment"             { type = string }
variable "artifact_retention_days" { type = number }

resource "random_id" "suffix" { byte_length = 4 }

locals { prefix = "${var.project_name}-${var.environment}" }

# --- Bucket artifacts: uploads, payloads, outputs, failures, benchmarks ---
resource "aws_s3_bucket" "artifacts" {
  bucket        = "${local.prefix}-artifacts-${random_id.suffix.hex}"
  force_destroy = true    # dev: cho phép terraform destroy dọn sạch
}

# --- Bucket models: tách riêng vì vòng đời hoàn toàn khác ---
# Artifact thì hết hạn sau 30 ngày. Model thì KHÔNG BAO GIỜ được tự xóa,
# và force_destroy = false để một lệnh destroy nhầm không thổi bay 16GB
# mà bạn phải upload lại mất 40 phút.
resource "aws_s3_bucket" "models" {
  bucket        = "${local.prefix}-models-${random_id.suffix.hex}"
  force_destroy = false
}

resource "aws_s3_bucket_versioning" "models" {
  bucket = aws_s3_bucket.models.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    id     = "expire-inference-artifacts"
    status = "Enabled"
    filter { prefix = "" }
    expiration { days = var.artifact_retention_days }
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }

  rule {
    id     = "expire-uploads-faster"
    status = "Enabled"
    filter { prefix = "uploads/" }
    expiration { days = 7 }     # ảnh đầu vào là thứ tốn chỗ nhất, dọn sớm
  }

  # Benchmark artifact là bằng chứng nghiệm thu, giữ lại.
  rule {
    id     = "keep-benchmarks"
    status = "Enabled"
    filter { prefix = "benchmarks/" }
    expiration { days = 365 }
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule { apply_server_side_encryption_by_default { sse_algorithm = "AES256" } }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_public_access_block" "models" {
  bucket                  = aws_s3_bucket.models.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# CORS: client PUT ảnh thẳng lên S3 từ trình duyệt.
resource "aws_s3_bucket_cors_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  cors_rule {
    allowed_methods = ["PUT"]
    allowed_origins = ["*"]      # Sprint 3: siết về đúng origin của demo
    allowed_headers = ["*"]
    expose_headers  = ["ETag"]
    max_age_seconds = 3000
  }
}

output "artifacts_bucket"     { value = aws_s3_bucket.artifacts.id }
output "artifacts_bucket_arn" { value = aws_s3_bucket.artifacts.arn }
output "models_bucket"        { value = aws_s3_bucket.models.id }
output "models_bucket_arn"    { value = aws_s3_bucket.models.arn }
```

### 4.4. Module registry

**File: `infrastructure/modules/registry/main.tf`**

```hcl
variable "project_name" { type = string }
variable "environment"  { type = string }

resource "aws_ecr_repository" "inference" {
  name                 = "${var.project_name}-${var.environment}-inference"
  image_tag_mutability = "MUTABLE"
  force_delete         = true
  image_scanning_configuration { scan_on_push = true }
}

# Image ~10GB/cái. Không có policy này, ECR sẽ âm thầm ăn tiền storage.
resource "aws_ecr_lifecycle_policy" "inference" {
  repository = aws_ecr_repository.inference.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Chỉ giữ 3 image gần nhất"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 3 }
      action       = { type = "expire" }
    }]
  })
}

output "repository_url"  { value = aws_ecr_repository.inference.repository_url }
output "repository_arn"  { value = aws_ecr_repository.inference.arn }
output "repository_name" { value = aws_ecr_repository.inference.name }
```

```bash
cd infrastructure
terraform init
terraform apply -target=module.storage -target=module.registry
```

---

## 5. T3 — Inference container (S2-A3)

### 5.1. Hợp đồng phải tuân thủ

Trích thẳng từ tài liệu AWS, đây là những điều không thương lượng:

| Yêu cầu | Giá trị |
|---|---|
| Cách chạy | `docker run <image> serve` — `serve` được nối sau image name |
| Port | 8080 |
| Endpoint | `GET /ping`, `POST /invocations` |
| Chấp nhận socket | trong 250ms |
| Health check | phải trả 200 **trong vòng 8 phút** kể từ khi start, trừ khi nới `container_startup_health_check_timeout_in_seconds` |
| `/ping` timeout | 2 giây mỗi lần |
| User | root |
| ENTRYPOINT | dạng exec, để nhận được SIGTERM |
| Model artifact | SageMaker đặt sẵn ở `/opt/ml/model`, chỉ đọc |

**Điểm mấu chốt về thiết kế:** container phải **nhận kết nối trong 250ms** nhưng model cần **nhiều phút** để load. Không thể load model rồi mới khởi động web server. Cách làm: bật uvicorn ngay lập tức, load model ở thread nền, `/ping` trả 503 cho tới khi sẵn sàng và 500 nếu load hỏng.

Đây cũng đúng khuyến nghị của AWS: `/ping` phải phản ánh trạng thái thật, đừng trả 200 cứng. Nếu trả 200 khi model chưa load, SageMaker sẽ dội request vào và mọi cái đều lỗi.

### 5.2. Dockerfile

**File: `inference/Dockerfile`**

```dockerfile
# Base image vLLM đã có sẵn CUDA + torch + vLLM khớp version.
# Tự build từ nvidia/cuda là một buổi chiều bạn không có.
# Pin version CHÍNH XÁC bằng con số đo được ở Sprint 1 T1.
FROM vllm/vllm-openai:v0.7.3

# SageMaker yêu cầu root.
USER root

# Base image có ENTRYPOINT trỏ vào OpenAI server. Xóa đi, ta tự phục vụ.
ENTRYPOINT []

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    SAGEMAKER_MODEL_DIR=/opt/ml/model

# HF_HUB_OFFLINE=1 là có chủ ý: model đến từ /opt/ml/model, KHÔNG từ internet.
# Nếu đường dẫn model sai, ta muốn nó fail ngay và ồn ào, chứ không âm thầm
# tải 16GB qua NAT gateway rồi tính tiền cho bạn.

RUN pip install --no-cache-dir \
        fastapi==0.115.6 \
        uvicorn==0.34.0 \
        boto3==1.35.90

WORKDIR /opt/program

# finchart/ được copy nguyên xi từ Sprint 1. Đây chính là điểm mấu chốt:
# container chạy CÙNG code với notebook baseline.
COPY finchart/ /opt/program/finchart/
COPY inference/serve.py /opt/program/serve.py

EXPOSE 8080

# Dạng exec để nhận SIGTERM. SageMaker gửi SIGTERM rồi SIGKILL sau 30s.
ENTRYPOINT ["python3", "/opt/program/serve.py"]
```

> **Không dùng `tini`.** Tài liệu AWS nói rõ nó bị rối với tham số `train`/`serve`.

**File: `inference/.dockerignore`**

```
**/__pycache__
**/*.pyc
.venv
data/
notebooks/
infrastructure/
.git
```

### 5.3. serve.py

**File: `inference/serve.py`**

```python
#!/usr/bin/env python3
"""SageMaker inference server cho FinChart VLM.

Hợp đồng: GET /ping, POST /invocations, port 8080, chạy bằng `serve`.

Điểm thiết kế cốt lõi: uvicorn bật NGAY, model load ở thread nền.
SageMaker đòi socket phản hồi trong 250ms, còn vLLM cần vài phút.
/ping báo trạng thái thật thay vì 200 cứng, để SageMaker biết khi nào
mới được gửi traffic vào — và biết mà thay instance nếu load hỏng.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from io import BytesIO
from urllib.parse import urlparse

import boto3
from fastapi import FastAPI, Request, Response, status
from PIL import Image

sys.path.insert(0, "/opt/program")

from finchart.config import (
    DEFAULT_ENGINE, DEFAULT_GENERATION, GenerationConfig,
    MODEL_VERSION, PARSER_VERSION, PROMPT_VERSION,
)

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}',
)
log = logging.getLogger("finchart.serve")

MODEL_DIR = os.environ.get("SAGEMAKER_MODEL_DIR", "/opt/ml/model")

app = FastAPI()
s3 = boto3.client("s3")

_state: dict = {"ready": False, "engine": None, "error": None, "load_seconds": None}


def _load_model() -> None:
    """Chạy ở thread nền. Cho tới khi xong, /ping trả 503."""
    from finchart.engine import VLMEngine
    try:
        t0 = time.perf_counter()
        log.info(f"Bắt đầu load model từ {MODEL_DIR}")
        engine = VLMEngine(DEFAULT_ENGINE, model_path=MODEL_DIR)
        log.info(f"Model load xong sau {engine.load_seconds:.1f}s, đang warmup")
        engine.warmup()
        _state["engine"] = engine
        _state["load_seconds"] = time.perf_counter() - t0
        _state["ready"] = True
        log.info(f"SẴN SÀNG sau {_state['load_seconds']:.1f}s")
    except Exception as e:
        # Bắt lỗi và báo qua /ping thay vì để process chết. Nếu process chết,
        # CloudWatch chỉ ghi "container exited" — vô dụng cho việc gỡ rối.
        log.exception("Load model THẤT BẠI")
        _state["error"] = f"{type(e).__name__}: {e}"


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_load_model, daemon=True).start()


@app.get("/ping")
def ping() -> Response:
    if _state["ready"]:
        return Response(status_code=status.HTTP_200_OK)
    if _state["error"]:
        # 500 -> SageMaker thay instance. Đúng ý ta: instance này hỏng thật.
        log.error(f"Health check fail: {_state['error']}")
        return Response(content=_state["error"], status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)
    # 503 = còn đang load. SageMaker sẽ thử lại tới khi hết
    # container_startup_health_check_timeout_in_seconds.
    return Response(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def _download_image(s3_uri: str) -> Image.Image:
    parsed = urlparse(s3_uri)
    obj = s3.get_object(Bucket=parsed.netloc, Key=parsed.path.lstrip("/"))
    return Image.open(BytesIO(obj["Body"].read()))


def _vram_peak_mb() -> float | None:
    try:
        import torch
        if torch.cuda.is_available():
            return round(torch.cuda.max_memory_allocated() / 1024**2, 1)
    except Exception:
        pass
    return None


@app.post("/invocations")
async def invocations(request: Request) -> Response:
    """Payload theo $defs/inferencePayload trong schemas/inference-contract.json.

    Luôn trả 200 kèm status trong body cho lỗi thuộc về dữ liệu (payload sai,
    ảnh hỏng): đó không phải lỗi của instance, và trả 5xx sẽ khiến SageMaker
    nghĩ container hỏng. Chỉ trả 5xx khi instance THỰC SỰ có vấn đề (chưa ready,
    OOM), vì khi đó ta MUỐN nó bị thay.
    """
    body = await request.body()
    t_start = time.perf_counter()
    job_id = None

    if not _state["ready"]:
        return Response(
            content=json.dumps({"status": "failed", "error_code": "INTERNAL_ERROR",
                                "error_message": "engine chưa sẵn sàng"}),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            media_type="application/json",
        )

    try:
        payload = json.loads(body)
        job_id = payload["job_id"]
        log.info(f"job_id={job_id} bắt đầu")

        t0 = time.perf_counter()
        image = _download_image(payload["image_s3_uri"])
        t_download = (time.perf_counter() - t0) * 1000

        gen = GenerationConfig(**payload.get("generation", DEFAULT_GENERATION.to_dict()))

        result = _state["engine"].infer(
            image=image,
            question=payload["question"],
            question_type=payload["question_type"],
            choices=payload.get("choices"),
            generation=gen,
        )

        result["timings_ms"]["image_download"] = round(t_download, 2)
        result["timings_ms"]["total"] = round((time.perf_counter() - t_start) * 1000, 2)

        out = {
            "job_id": job_id,
            "status": "completed",
            "model_version": MODEL_VERSION,
            "prompt_version": PROMPT_VERSION,
            "parser_version": PARSER_VERSION,
            "engine_config": DEFAULT_ENGINE.to_dict(),
            "generation_config": gen.to_dict(),
            "resources": {"vram_peak_mb": _vram_peak_mb(),
                          "container_id": os.environ.get("HOSTNAME")},
            **result,
        }
        log.info(f"job_id={job_id} xong trong {out['timings_ms']['total']:.0f}ms "
                 f"-> {out['parsed_answer']!r}")
        return Response(content=json.dumps(out, ensure_ascii=False),
                        status_code=200, media_type="application/json")

    except (KeyError, json.JSONDecodeError, TypeError) as e:
        log.error(f"job_id={job_id} payload sai: {e}")
        return Response(
            content=json.dumps({"job_id": job_id, "status": "failed",
                                "error_code": "VALIDATION_ERROR", "error_message": str(e)}),
            status_code=200, media_type="application/json",
        )

    except Exception as e:
        oom = "out of memory" in str(e).lower() or "CUDA" in str(e)
        code = "OUT_OF_MEMORY" if oom else "INFERENCE_ERROR"
        log.exception(f"job_id={job_id} inference lỗi")
        # OOM -> 5xx: instance đã hỏng thật, SageMaker nên thay nó.
        # Lỗi khác -> 200 + status failed: ghi nhận rồi đi tiếp.
        return Response(
            content=json.dumps({"job_id": job_id, "status": "failed",
                                "error_code": code, "error_message": str(e)[:500]}),
            status_code=500 if oom else 200,
            media_type="application/json",
        )


if __name__ == "__main__":
    # SageMaker gọi: docker run <image> serve
    if len(sys.argv) > 1 and sys.argv[1] != "serve":
        log.warning(f"Tham số lạ: {sys.argv[1:]}, vẫn khởi động server")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="info", access_log=False)
```

> **Vì sao lỗi dữ liệu trả 200 mà OOM trả 500:** SageMaker đọc HTTP status để đánh giá sức khỏe instance. Ảnh hỏng không có nghĩa GPU hỏng — trả 500 cho nó sẽ khiến SageMaker thay instance oan, và cold start lại 8 phút. OOM thì ngược lại: instance thực sự đã ở trạng thái xấu, thay là đúng. Bảng `errorCode` trong contract chính là để ghi lại khác biệt này.
>
> Cả hai đường đều sinh SNS notification, và Result Lambda phân biệt bằng `error_code` chứ không bằng HTTP status.

### 5.4. Build và test local

**File: `scripts/build-image.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail

REGION="${AWS_REGION:-ap-southeast-1}"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
REPO_NAME="${1:?dùng: build-image.sh <ecr-repo-name> [tag]}"
TAG="${2:-$(git rev-parse --short HEAD)}"
ECR_URI="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com/${REPO_NAME}"

# Build từ thư mục gốc repo để COPY finchart/ hoạt động.
cd "$(dirname "$0")/.."

echo "==> Build ${ECR_URI}:${TAG}"
docker build -f inference/Dockerfile -t "${ECR_URI}:${TAG}" -t "${ECR_URI}:latest" .

echo "==> Đăng nhập ECR"
aws ecr get-login-password --region "${REGION}" \
  | docker login --username AWS --password-stdin "${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

echo "==> Push (~10GB, lần đầu mất 10-20 phút)"
docker push "${ECR_URI}:${TAG}"
docker push "${ECR_URI}:latest"

echo "${ECR_URI}:${TAG}"
```

**Test local trước khi push** — đây là 20 phút cứu bạn khỏi vài giờ:

```bash
# Mô phỏng đúng cách SageMaker chạy: /opt/ml/model mount read-only, tham số `serve`
docker run --rm --gpus all -p 8080:8080 \
  -v ~/.cache/huggingface/hub/models--Qwen--Qwen2.5-VL-7B-Instruct/snapshots/<hash>:/opt/ml/model:ro \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_REGION \
  <image>:latest serve

# Cửa sổ khác — /ping phải trả 503 rồi mới sang 200
while true; do
  code=$(curl -s -o /dev/null -w "%{http_code}" localhost:8080/ping)
  echo "$(date +%T) ping -> $code"
  [ "$code" = "200" ] && break
  [ "$code" = "500" ] && { echo "LOAD HỎNG"; break; }
  sleep 5
done
```

**Bấm giờ đoạn 503→200 này.** Đó là `load_seconds` thật của bạn trong container. Nếu nó vượt quá `container_startup_health_check_timeout_in_seconds`, endpoint sẽ không bao giờ InService. Trên EC2 còn chậm hơn (phải kéo model từ S3 trước).

```bash
# /invocations
aws s3 cp test-chart.png s3://<artifacts-bucket>/uploads/test.png

curl -s -X POST localhost:8080/invocations \
  -H 'Content-Type: application/json' \
  -d '{
    "job_id": "00000000-0000-0000-0000-000000000001",
    "image_s3_uri": "s3://<artifacts-bucket>/uploads/test.png",
    "question": "What is the highest revenue value shown?",
    "question_type": "qa",
    "prompt_version": "v1",
    "generation": {"temperature": 0.0, "max_tokens": 256}
  }' | jq
```

**Nghiệm thu T3 (S2-A3):**
- [ ] `/ping` trả 503 → 200, không phải 200 ngay lập tức
- [ ] Đo được thời gian tới lúc ready, và nó < `container_startup_health_check_timeout_in_seconds`
- [ ] `/invocations` trả response khớp `$defs/inferenceResult`
- [ ] Payload rác → 200 + `VALIDATION_ERROR` (không phải 500)
- [ ] `parsed_answer` khớp với những gì baseline Sprint 1 cho ra trên cùng ảnh + câu hỏi

> Gạch đầu dòng cuối là bài test giá trị nhất Sprint 2. Nếu container và notebook cho kết quả khác nhau trên cùng input, có thứ gì đó đã trôi. Tìm ra ngay bây giờ, đừng để tới Sprint 3.

---

## 6. T4 — Đưa model lên S3

```bash
# Tải model đúng revision đã pin ở Sprint 1
huggingface-cli download Qwen/Qwen2.5-VL-7B-Instruct \
  --revision <commit-hash-từ-S1-A4> \
  --local-dir ./models/qwen2.5-vl-7b-instruct \
  --exclude "*.pth" "*.bin"     # bỏ trùng lặp nếu đã có safetensors

du -sh ./models/qwen2.5-vl-7b-instruct    # <-- ghi lại: model_data_download_timeout

# Upload không nén. SageMaker sẽ nạp thẳng vào /opt/ml/model.
aws s3 sync ./models/qwen2.5-vl-7b-instruct/ \
  "s3://<models-bucket>/models/qwen2.5-vl-7b-instruct/" \
  --exclude ".git/*" --exclude "*.md"

aws s3 ls "s3://<models-bucket>/models/qwen2.5-vl-7b-instruct/" --human-readable --summarize
```

**Bắt buộc phải có:** `config.json`, `*.safetensors`, `model.safetensors.index.json`, `preprocessor_config.json`, `tokenizer.json`, `tokenizer_config.json`, `chat_template.json` (hoặc chat template nằm trong `tokenizer_config.json`).

> **Thiếu `preprocessor_config.json` hay chat template** → container load được nhưng prompt build sai, và bạn sẽ nhận về những câu trả lời vô nghĩa mà không hiểu vì sao. Kiểm tra danh sách file *trước khi* tạo endpoint.

> **`s3_uri` phải kết thúc bằng `/`** khi `s3_data_type = "S3Prefix"`. Thiếu dấu gạch chéo là một trong những lỗi khó đoán nhất của SageMaker.

---

## 7. T5 — Module inference (SageMaker) — S2-A1

**File: `infrastructure/modules/inference/main.tf`**

```hcl
variable "project_name"          { type = string }
variable "environment"           { type = string }
variable "image_uri"             { type = string }
variable "models_bucket"         { type = string }
variable "models_bucket_arn"     { type = string }
variable "artifacts_bucket"      { type = string }
variable "artifacts_bucket_arn"  { type = string }
variable "model_s3_prefix"       { type = string }
variable "instance_type"         { type = string }
variable "success_topic_arn"     { type = string }
variable "error_topic_arn"       { type = string }
variable "container_startup_health_check_timeout_in_seconds" { type = number }
variable "model_data_download_timeout_in_seconds"            { type = number }
variable "volume_size_in_gb"                                 { type = number }
variable "max_concurrent_invocations_per_instance"           { type = number }
variable "max_instance_count"                                { type = number }
variable "max_pixels"                                        { type = number }

locals {
  prefix       = "${var.project_name}-${var.environment}"
  variant_name = "AllTraffic"
}

# ---------------------------------------------------------------------
# IAM: execution role. Least privilege — liệt kê từng action.
# ---------------------------------------------------------------------
data "aws_iam_policy_document" "sagemaker_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sagemaker" {
  name               = "${local.prefix}-sagemaker-exec"
  assume_role_policy = data.aws_iam_policy_document.sagemaker_assume.json
}

data "aws_iam_policy_document" "sagemaker" {
  # Đọc model. Chỉ đọc, chỉ đúng prefix.
  statement {
    sid       = "ReadModelArtifacts"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [var.models_bucket_arn, "${var.models_bucket_arn}/${var.model_s3_prefix}*"]
  }

  # Đọc payload + ảnh, ghi output.
  statement {
    sid       = "ReadInferenceInput"
    actions   = ["s3:GetObject"]
    resources = ["${var.artifacts_bucket_arn}/payloads/*", "${var.artifacts_bucket_arn}/uploads/*"]
  }

  statement {
    sid       = "WriteInferenceOutput"
    actions   = ["s3:PutObject"]
    resources = ["${var.artifacts_bucket_arn}/outputs/*", "${var.artifacts_bucket_arn}/failures/*"]
  }

  # Bắt buộc: không có quyền này thì SNS notification KHÔNG BAO GIỜ được gửi,
  # và endpoint vẫn báo "khỏe". Job của bạn sẽ kẹt ở 'submitted' vĩnh viễn
  # mà không có lấy một dòng lỗi.
  statement {
    sid       = "PublishNotifications"
    actions   = ["sns:Publish"]
    resources = [var.success_topic_arn, var.error_topic_arn]
  }

  statement {
    sid       = "PullImage"
    actions   = ["ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability",
                 "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"]
    resources = ["*"]     # GetAuthorizationToken không hỗ trợ resource-level
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
                 "logs:DescribeLogStreams", "cloudwatch:PutMetricData"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sagemaker" {
  role   = aws_iam_role.sagemaker.id
  policy = data.aws_iam_policy_document.sagemaker.json
}

# ---------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------
resource "aws_sagemaker_model" "vlm" {
  # Tên có hash của image: đổi image => tài nguyên mới => endpoint update sạch.
  name               = "${local.prefix}-vlm-${substr(sha256(var.image_uri), 0, 8)}"
  execution_role_arn = aws_iam_role.sagemaker.arn

  primary_container {
    image = var.image_uri
    mode  = "SingleModel"

    # Model không nén. SageMaker giải nén sẵn vào /opt/ml/model.
    # Nếu dùng model_data_url thì bắt buộc phải là tar.gz -- với 16GB thì
    # nén/giải nén là thời gian vứt đi thuần túy.
    model_data_source {
      s3_data_source {
        s3_uri           = "s3://${var.models_bucket}/${var.model_s3_prefix}"
        s3_data_type     = "S3Prefix"
        compression_type = "None"
      }
    }

    environment = {
      SAGEMAKER_MODEL_DIR   = "/opt/ml/model"
      FINCHART_MAX_PIXELS   = tostring(var.max_pixels)
      # Không nhét secret vào đây: environment của model hiện nguyên văn
      # trong DescribeModel với bất kỳ ai có quyền sagemaker:DescribeModel.
    }
  }

  lifecycle { create_before_destroy = true }
}

# ---------------------------------------------------------------------
# Endpoint configuration -- trái tim của kiến trúc async
# ---------------------------------------------------------------------
resource "aws_sagemaker_endpoint_configuration" "vlm" {
  name = "${local.prefix}-vlm-cfg-${substr(sha256(aws_sagemaker_model.vlm.name), 0, 8)}"

  production_variants {
    variant_name           = local.variant_name
    model_name             = aws_sagemaker_model.vlm.name
    initial_instance_count = 1
    instance_type          = var.instance_type
    volume_size_in_gb      = var.volume_size_in_gb

    # HAI DÒNG DƯỚI LÀ THỨ QUYẾT ĐỊNH ENDPOINT SỐNG HAY CHẾT.
    # Mặc định health check là 8 phút; vLLM load 7B từ S3 lâu hơn thế.
    # Thiếu chúng, endpoint vào trạng thái Failed và CloudWatch không nói
    # rõ nguyên nhân.
    container_startup_health_check_timeout_in_seconds = var.container_startup_health_check_timeout_in_seconds
    model_data_download_timeout_in_seconds            = var.model_data_download_timeout_in_seconds
  }

  async_inference_config {
    client_config {
      # 1: vLLM LLM class không thread-safe, ta serialize bằng lock (ADR-001).
      max_concurrent_invocations_per_instance = var.max_concurrent_invocations_per_instance
    }

    output_config {
      s3_output_path  = "s3://${var.artifacts_bucket}/outputs/"
      s3_failure_path = "s3://${var.artifacts_bucket}/failures/"

      notification_config {
        success_topic = var.success_topic_arn
        error_topic   = var.error_topic_arn
        # Nhét luôn response vào SNS message: Result Lambda đọc được kết quả
        # mà không cần thêm một lượt GET S3. Chỉ hiệu lực với payload nhỏ --
        # response của ta chỉ vài KB nên vừa. Lambda VẪN phải có nhánh
        # fallback đọc outputLocation, vì response lớn sẽ bị lược bỏ.
        include_inference_response_in = ["SUCCESS_NOTIFICATION_TOPIC", "ERROR_NOTIFICATION_TOPIC"]
      }
    }
  }

  lifecycle { create_before_destroy = true }
}

resource "aws_sagemaker_endpoint" "vlm" {
  name                 = "${local.prefix}-vlm-async"
  endpoint_config_name = aws_sagemaker_endpoint_configuration.vlm.name

  timeouts {
    create = "45m"     # cold start GPU + kéo model 16GB: kiên nhẫn
    update = "45m"
  }
}

# ---------------------------------------------------------------------
# Autoscale to zero -- thứ giữ hóa đơn ở mức $0 lúc rảnh
# ---------------------------------------------------------------------
resource "aws_appautoscaling_target" "vlm" {
  service_namespace  = "sagemaker"
  resource_id        = "endpoint/${aws_sagemaker_endpoint.vlm.name}/variant/${local.variant_name}"
  scalable_dimension = "sagemaker:variant:DesiredInstanceCount"
  min_capacity       = 0     # <-- CHỈ async inference mới cho phép số 0 này
  max_capacity       = var.max_instance_count
}

# Policy 1: target tracking trên backlog. Xử lý lúc tải tăng.
resource "aws_appautoscaling_policy" "backlog" {
  name               = "${local.prefix}-backlog-tracking"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.vlm.service_namespace
  resource_id        = aws_appautoscaling_target.vlm.resource_id
  scalable_dimension = aws_appautoscaling_target.vlm.scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value = 5.0
    customized_metric_specification {
      metric_name = "ApproximateBacklogSizePerInstance"
      namespace   = "AWS/SageMaker"
      statistic   = "Average"
      dimensions {
        name  = "EndpointName"
        value = aws_sagemaker_endpoint.vlm.name
      }
    }
    scale_in_cooldown  = 600    # xuống chậm: đừng giết instance vừa mới ấm
    scale_out_cooldown = 300
  }
}

# Policy 2: bật dậy từ 0. KHÔNG CÓ CÁI NÀY, request đầu tiên sẽ nằm chờ
# trong hàng đợi cho tới khi backlog vượt target_value = 5 -- tức là bạn
# phải gửi 5 request mới có cái đầu tiên chạy. Với demo thì đó là thảm họa.
resource "aws_appautoscaling_policy" "scale_up_from_zero" {
  name               = "${local.prefix}-scale-up-from-zero"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.vlm.service_namespace
  resource_id        = aws_appautoscaling_target.vlm.resource_id
  scalable_dimension = aws_appautoscaling_target.vlm.scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    metric_aggregation_type = "Average"
    cooldown                = 300
    step_adjustment {
      metric_interval_lower_bound = 0
      scaling_adjustment          = 1
    }
  }
}

# Alarm kích hoạt policy 2. HasBacklogWithoutCapacity = 1 nghĩa là
# "có request đang chờ mà không có instance nào".
resource "aws_cloudwatch_metric_alarm" "has_backlog_without_capacity" {
  alarm_name          = "${local.prefix}-has-backlog-without-capacity"
  metric_name         = "HasBacklogWithoutCapacity"
  namespace           = "AWS/SageMaker"
  statistic           = "Average"
  period              = 60
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "missing"     # "missing" chứ không phải "notBreaching":
                                      # lúc scale-to-zero metric ngừng phát,
                                      # và ta không muốn alarm hiểu nhầm là OK.
  dimensions   = { EndpointName = aws_sagemaker_endpoint.vlm.name }
  alarm_actions = [aws_appautoscaling_policy.scale_up_from_zero.arn]
}

output "endpoint_name"      { value = aws_sagemaker_endpoint.vlm.name }
output "endpoint_arn"       { value = aws_sagemaker_endpoint.vlm.arn }
output "execution_role_arn" { value = aws_iam_role.sagemaker.arn }
```

> **Hai policy, không phải một.** Target tracking một mình sẽ không bao giờ đánh thức endpoint từ 0, vì khi có 0 instance thì `ApproximateBacklogSizePerInstance` là phép chia cho 0 — metric không phát. `HasBacklogWithoutCapacity` sinh ra chính xác cho trường hợp này. Đây là chi tiết được ghi rõ trong tài liệu AWS và là chỗ hầu hết mọi người mắc kẹt.

---

## 8. T6 — Lambdas (S2-A4, S2-A5)

### 8.1. Chiến lược đóng gói: stdlib thuần

Cả ba Lambda **chỉ dùng thư viện chuẩn Python + boto3** (boto3 có sẵn trong Lambda runtime). Không `requests`, không `PyJWT`, không `cryptography`.

**Vì sao đáng để kỷ luật như vậy:**

| Hệ quả | Ý nghĩa |
|---|---|
| `archive_file` là đủ | Không cần Docker để build Lambda, không cần layer biên dịch sẵn |
| Chạy trên Windows | `cryptography` phải build binary Linux — trên Windows là địa ngục |
| Deploy nhanh | Zip ~10KB thay vì 50MB |
| Không lệch version | Không có gì để lệch |

**Xác thực JWT — hệ quả trực tiếp của quyết định trên.** Supabase ký JWT bằng HS256 (JWT secret đời cũ) **hoặc** khóa bất đối xứng ES256/RS256 (JWKS, mặc định của project mới). Verify tại chỗ nghĩa là phải xử lý cả hai và kéo theo thư viện crypto.

Thay vào đó: **gọi `GET /auth/v1/user` của Supabase kèm JWT của client.** Supabase tự verify và trả về user. Hoạt động với cả hai kiểu ký, không cần crypto, chỉ `urllib`. Đổi lại là thêm một round-trip ~100ms mỗi request — hoàn toàn chấp nhận được khi latency nằm ngoài mục tiêu (mục 1 proposal).

> Muốn tối ưu sau này: cache JWKS và verify tại chỗ. Nhưng đừng làm ở Sprint 2. Ghi nó vào future work.

### 8.2. Lambda layer chứa code dùng chung

**File: `scripts/build-lambda-layer.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

LAYER_DIR="build/layer/python/finchart"
rm -rf build/layer
mkdir -p "$LAYER_DIR"

# CHỈ các module stdlib-thuần. dataset.py kéo theo PIL, engine.py kéo theo
# vLLM -- cả hai đều không có chỗ trong Lambda.
cp finchart/__init__.py  "$LAYER_DIR/"
cp finchart/types.py     "$LAYER_DIR/"
cp finchart/config.py    "$LAYER_DIR/"
cp finchart/contract.py  "$LAYER_DIR/"

# Chốt chặn: import thử bằng python trần, không có thư viện ngoài.
PYTHONPATH="build/layer/python" python -c "
from finchart.contract import idempotency_key, can_transition
from finchart.config import MODEL_VERSION, PROMPT_VERSION
print('Layer OK:', MODEL_VERSION, PROMPT_VERSION)
"
echo "==> build/layer sẵn sàng"
```

> Bước kiểm tra import cuối cùng bắt lỗi ngay tại máy bạn. Nếu ai đó lỡ thêm `from PIL import Image` vào `config.py`, bạn biết ngay bây giờ, chứ không phải qua một `ImportError` lúc runtime trên CloudWatch lúc 11 giờ đêm.

### 8.3. Tiện ích Supabase dùng chung

**File: `lambdas/common/supabase_client.py`** — copy vào từng lambda lúc build.

```python
"""Client Supabase tối giản dùng stdlib. Không có requests."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

import boto3

_secrets = boto3.client("secretsmanager")
_cache: dict = {}


def _load_secrets() -> dict:
    """Đọc một lần mỗi cold start, cache trong bộ nhớ."""
    if "secrets" not in _cache:
        arn = os.environ["SUPABASE_SECRET_ARN"]
        _cache["secrets"] = json.loads(_secrets.get_secret_value(SecretId=arn)["SecretString"])
    return _cache["secrets"]


def _request(method: str, path: str, body: dict | list | None = None,
             extra_headers: dict | None = None, timeout: int = 10) -> tuple[int, object]:
    s = _load_secrets()
    url = f"{s['url'].rstrip('/')}{path}"
    headers = {
        "apikey": s["service_role_key"],
        "Authorization": f"Bearer {s['service_role_key']}",
        "Content-Type": "application/json",
    }
    headers.update(extra_headers or {})

    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def rpc(fn: str, params: dict) -> object:
    status, body = _request("POST", f"/rest/v1/rpc/{fn}", params)
    if status >= 400:
        raise RuntimeError(f"RPC {fn} lỗi {status}: {body}")
    return body


def get_job(job_id: str) -> dict | None:
    status, body = _request("GET", f"/rest/v1/jobs?id=eq.{job_id}&select=*")
    if status >= 400:
        raise RuntimeError(f"get_job lỗi {status}: {body}")
    return body[0] if body else None


def update_job_if_not_terminal(job_id: str, patch: dict) -> dict | None:
    """Update CÓ ĐIỀU KIỆN. Đây là chốt chặn idempotency của result-handler.

    SNS giao at-least-once, nên hàm này SẼ bị gọi hai lần cho cùng một job.
    Điều kiện status=not.in.(completed,failed) đẩy việc phân xử về Postgres:
    lần gọi thứ hai khớp 0 dòng và trả về None. Không có race, vì đây là
    một câu UPDATE duy nhất, atomic.

    Trả về job đã update, hoặc None nếu job đã ở trạng thái cuối (= trùng).
    """
    status, body = _request(
        "PATCH",
        f"/rest/v1/jobs?id=eq.{job_id}&status=not.in.(completed,failed)",
        patch,
        extra_headers={"Prefer": "return=representation"},
    )
    if status >= 400:
        raise RuntimeError(f"update_job lỗi {status}: {body}")
    return body[0] if body else None


def verify_jwt(token: str) -> dict | None:
    """Nhờ chính Supabase verify. Chạy với cả HS256 lẫn khóa bất đối xứng,
    và không cần thư viện crypto nào. Trả về user, hoặc None nếu token sai."""
    s = _load_secrets()
    req = urllib.request.Request(
        f"{s['url'].rstrip('/')}/auth/v1/user",
        headers={"apikey": s["anon_key"], "Authorization": f"Bearer {token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError:
        return None
```

### 8.4. Lambda: create-job

**File: `lambdas/create-job/handler.py`**

```python
"""POST /jobs — Lambda Function URL.

Verify JWT của Supabase, validate, tạo job idempotent, trả presigned PUT.
KHÔNG gọi SageMaker: việc đó do submit-job làm, kích hoạt bởi S3 event.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import boto3

from finchart.config import MODEL_VERSION, PROMPT_VERSION
from finchart.contract import idempotency_key
from supabase_client import rpc, verify_jwt

log = logging.getLogger()
log.setLevel(logging.INFO)

s3 = boto3.client("s3")

ARTIFACTS_BUCKET = os.environ["ARTIFACTS_BUCKET"]
UPLOAD_URL_TTL = 900        # 15 phút. Phải khớp docs và phần reaper ở Sprint 3.
MAX_IMAGE_BYTES = 10 * 1024 * 1024

ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp"}
VALID_QUESTION_TYPES = {"true_false", "multiple_choice", "qa"}


def _response(code: int, body: dict, request_id: str | None = None) -> dict:
    headers = {"Content-Type": "application/json",
               "Access-Control-Allow-Origin": "*"}
    if request_id:
        headers["X-Request-Id"] = request_id
    return {"statusCode": code, "headers": headers,
            "body": json.dumps(body, ensure_ascii=False)}


def _validate(body: dict) -> str | None:
    """Trả về thông báo lỗi, hoặc None nếu hợp lệ. Ánh xạ createJobRequest trong contract."""
    q = body.get("question")
    if not isinstance(q, str) or not (1 <= len(q) <= 2000):
        return "question phải là chuỗi dài 1..2000"

    qt = body.get("question_type")
    if qt not in VALID_QUESTION_TYPES:
        return f"question_type phải thuộc {sorted(VALID_QUESTION_TYPES)}"

    if qt == "multiple_choice":
        ch = body.get("choices")
        if not isinstance(ch, list) or not (2 <= len(ch) <= 8):
            return "multiple_choice cần choices là list 2..8 phần tử"
        if not all(isinstance(c, str) and c.strip() for c in ch):
            return "choices phải là các chuỗi không rỗng"

    sha = body.get("image_sha256")
    if not isinstance(sha, str) or len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
        return "image_sha256 phải là hex thường 64 ký tự"

    ct = body.get("image_content_type")
    if ct not in ALLOWED_CONTENT_TYPES:
        return f"image_content_type phải thuộc {sorted(ALLOWED_CONTENT_TYPES)}"

    n = body.get("image_bytes")
    if not isinstance(n, int) or not (0 < n <= MAX_IMAGE_BYTES):
        return f"image_bytes phải trong 1..{MAX_IMAGE_BYTES}"

    return None


def handler(event, context):
    request_id = context.aws_request_id
    log.info(json.dumps({"request_id": request_id, "event": "create_job_start"}))

    # ---- Auth ----
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    auth = headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        return _response(401, {"error": "Thiếu bearer token"}, request_id)

    user = verify_jwt(auth[7:])
    if not user or not user.get("id"):
        return _response(401, {"error": "Token không hợp lệ"}, request_id)
    user_id = user["id"]

    # ---- Validate ----
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _response(400, {"error": "JSON không hợp lệ"}, request_id)

    if err := _validate(body):
        return _response(400, {"error": err, "error_code": "VALIDATION_ERROR"}, request_id)

    # ---- Idempotency ----
    # Cùng công thức với finchart/contract.py, được test ở tests/unit/test_contract.py.
    # prompt_version + model_version nằm trong key: bump prompt = job mới.
    key = idempotency_key(
        image_sha256=body["image_sha256"],
        question=body["question"],
        question_type=body["question_type"],
        choices=body.get("choices"),
    )

    # ---- Tạo job (atomic ở phía Postgres) ----
    rows = rpc("create_job", {
        "p_user_id": user_id,
        "p_idempotency_key": key,
        "p_image_sha256": body["image_sha256"],
        "p_image_content_type": body["image_content_type"],
        "p_image_bytes": body["image_bytes"],
        "p_question": body["question"].strip(),
        "p_question_type": body["question_type"],
        "p_choices": body.get("choices"),
        "p_model_version": MODEL_VERSION,
        "p_prompt_version": PROMPT_VERSION,
    })
    row = rows[0]
    job_id, job_status, is_duplicate = row["job_id"], row["job_status_out"], row["is_duplicate"]

    log.info(json.dumps({"request_id": request_id, "job_id": job_id,
                         "duplicate": is_duplicate, "status": job_status}))

    # ---- Trùng: KHÔNG cấp upload URL, KHÔNG chạy inference mới ----
    if is_duplicate:
        return _response(200, {
            "job_id": job_id, "status": job_status, "duplicate": True,
            "upload_url": None, "upload_expires_at": None,
        }, request_id)

    # ---- Job mới: cấp presigned PUT ----
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[body["image_content_type"]]
    key_s3 = f"uploads/{job_id}.{ext}"

    upload_url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": ARTIFACTS_BUCKET,
            "Key": key_s3,
            "ContentType": body["image_content_type"],
            # Ghim size vào chữ ký: client không thể upload 5GB bằng URL cấp cho 2MB.
            "ContentLength": body["image_bytes"],
        },
        ExpiresIn=UPLOAD_URL_TTL,
    )

    # Ghi lại key để submit-job và phần gỡ rối biết tìm ở đâu.
    rpc("set_job_image_key", {"p_job_id": job_id, "p_image_s3_key": key_s3})

    return _response(201, {
        "job_id": job_id,
        "status": "pending",
        "duplicate": False,
        "upload_url": upload_url,
        "upload_expires_at": (datetime.now(timezone.utc)
                              + timedelta(seconds=UPLOAD_URL_TTL)).isoformat(),
    }, request_id)
```

Thêm RPC còn thiếu:

```bash
supabase migration new set_job_image_key
```

```sql
create or replace function public.set_job_image_key(p_job_id uuid, p_image_s3_key text)
returns void
language sql
security definer
set search_path = public
as $$
    update public.jobs set image_s3_key = p_image_s3_key
    where id = p_job_id and image_s3_key is null;
$$;

revoke all on function public.set_job_image_key from public, anon, authenticated;
grant execute on function public.set_job_image_key to service_role;
```

> `ContentLength` trong presigned params khiến S3 từ chối bất kỳ upload nào lệch kích thước đã khai. Không có nó, "validation kích thước ảnh" của bạn chỉ là một lời đề nghị lịch sự mà client tùy ý phớt lờ.

### 8.5. Lambda: submit-job (S2-A4)

**File: `lambdas/submit-job/handler.py`**

```python
"""Kích hoạt bởi S3 ObjectCreated trên uploads/. Gọi SageMaker Async.

Không có API nào gọi Lambda này. Việc ảnh xuất hiện trong S3 CHÍNH LÀ tín hiệu
submit. Nhờ vậy không tồn tại trạng thái "đã tạo job nhưng quên submit".
"""
from __future__ import annotations

import json
import logging
import os
import urllib.parse

import boto3

from finchart.config import DEFAULT_GENERATION, PROMPT_VERSION
from supabase_client import get_job, update_job_if_not_terminal

log = logging.getLogger()
log.setLevel(logging.INFO)

s3 = boto3.client("s3")
sm = boto3.client("sagemaker-runtime")

ARTIFACTS_BUCKET  = os.environ["ARTIFACTS_BUCKET"]
ENDPOINT_NAME     = os.environ["ENDPOINT_NAME"]
INVOCATION_TIMEOUT = int(os.environ.get("INVOCATION_TIMEOUT_SECONDS", "900"))


def _fail(job_id: str, code: str, message: str) -> None:
    update_job_if_not_terminal(job_id, {
        "status": "failed", "error_code": code, "error_message": message[:500],
        "completed_at": "now()",
    })


def _handle_one(bucket: str, key: str) -> None:
    # uploads/{job_id}.{ext} -> job_id. Key do CHÍNH TA sinh ở create-job,
    # nên format là đảm bảo, không phải phỏng đoán.
    filename = key.split("/")[-1]
    job_id = filename.rsplit(".", 1)[0]
    log.info(json.dumps({"job_id": job_id, "event": "submit_start", "s3_key": key}))

    job = get_job(job_id)
    if job is None:
        log.error(json.dumps({"job_id": job_id, "error": "không thấy job"}))
        return      # Không raise: retry cũng không cứu được. Ảnh mồ côi, để lifecycle dọn.

    if job["status"] != "pending":
        # Đã submit rồi. Xảy ra khi S3 giao event trùng, hoặc khi Lambda retry.
        log.info(json.dumps({"job_id": job_id, "event": "bỏ qua",
                             "reason": f"status={job['status']}"}))
        return

    # ---- Dựng payload theo $defs/inferencePayload ----
    payload = {
        "job_id": job_id,
        "image_s3_uri": f"s3://{bucket}/{key}",
        "image_sha256": job["image_sha256"],
        "question": job["question"],
        "question_type": job["question_type"],
        "choices": job.get("choices"),
        "prompt_version": PROMPT_VERSION,
        "generation": DEFAULT_GENERATION.to_dict(),
    }
    payload_key = f"payloads/{job_id}.json"
    s3.put_object(
        Bucket=ARTIFACTS_BUCKET, Key=payload_key,
        Body=json.dumps(payload, ensure_ascii=False).encode(),
        ContentType="application/json",
    )
    input_uri = f"s3://{ARTIFACTS_BUCKET}/{payload_key}"

    # ---- Gọi SageMaker ----
    try:
        resp = sm.invoke_endpoint_async(
            EndpointName=ENDPOINT_NAME,
            InputLocation=input_uri,
            ContentType="application/json",
            # ĐÂY LÀ CHI TIẾT QUAN TRỌNG NHẤT CỦA TOÀN BỘ KIẾN TRÚC.
            # SageMaker phát lại đúng giá trị này trong SNS notification
            # dưới field `inferenceId`. Nhờ vậy result-handler map thẳng
            # notification -> job, không cần bảng phụ, không có race.
            # Giới hạn 64 ký tự; UUID là 36.
            InferenceId=job_id,
            InvocationTimeoutSeconds=INVOCATION_TIMEOUT,
        )
    except sm.exceptions.ValidationError as e:
        _fail(job_id, "SUBMIT_FAILED", f"SageMaker từ chối: {e}")
        return
    except Exception as e:
        # Lỗi tạm thời (throttle, endpoint đang updating): raise để Lambda retry.
        log.exception(json.dumps({"job_id": job_id, "error": "invoke lỗi"}))
        raise

    output_location = resp.get("OutputLocation")
    log.info(json.dumps({"job_id": job_id, "event": "đã_submit",
                         "output_location": output_location}))

    updated = update_job_if_not_terminal(job_id, {
        "status": "submitted",
        "inference_id": job_id,      # bằng id: dư thừa có chủ ý, để trace nhìn là hiểu
        "input_s3_uri": input_uri,
        "output_s3_uri": output_location,
        "submitted_at": "now()",
    })

    if updated is None:
        # Job đã ở trạng thái cuối. Hiếm nhưng có thật: khi inference nhanh tới mức
        # SNS -> result-handler chạy xong TRƯỚC khi ta kịp ghi 'submitted'.
        # Đây là lý do trigger DB tồn tại -- kết quả cuối không bị đè.
        log.warning(json.dumps({"job_id": job_id,
                                "event": "job đã terminal trước khi ghi submitted"}))


def handler(event, context):
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        try:
            _handle_one(bucket, key)
        except Exception:
            log.exception(json.dumps({"s3_key": key, "error": "handler lỗi"}))
            raise    # để Lambda retry + DLQ nhận nếu vẫn hỏng
    return {"ok": True}
```

> **Race ở cuối hàm không phải giả tưởng.** Với ảnh nhỏ và endpoint đang ấm, SageMaker có thể chạy xong và bắn SNS trong lúc `submit-job` còn đang chờ Supabase. Khi đó `result-handler` ghi `completed` trước, rồi `submit-job` cố ghi `submitted` — và bị `update_job_if_not_terminal` chặn. Job giữ nguyên `completed`. Đúng như mong muốn. Nếu trước đó bạn thấy trigger state machine là thừa, thì đây chính là ca nó cứu bạn.

### 8.6. Lambda: result-handler (S2-A5)

**File: `lambdas/result-handler/handler.py`**

```python
"""Kích hoạt bởi SNS success/error topic của SageMaker.

BẮT BUỘC IDEMPOTENT: SNS giao at-least-once. Hàm này SẼ chạy hai lần cho
cùng một job. Tính chất đó được đảm bảo bởi update có điều kiện ở Postgres,
không phải bởi logic trong Lambda.
"""
from __future__ import annotations

import json
import logging
import os
from urllib.parse import urlparse

import boto3

from supabase_client import update_job_if_not_terminal

log = logging.getLogger()
log.setLevel(logging.INFO)

s3 = boto3.client("s3")


def _read_output(output_location: str) -> dict | None:
    try:
        p = urlparse(output_location)
        obj = s3.get_object(Bucket=p.netloc, Key=p.path.lstrip("/"))
        return json.loads(obj["Body"].read())
    except Exception:
        log.exception(json.dumps({"error": "không đọc được output", "uri": output_location}))
        return None


def _map_failure(reason: str) -> str:
    r = (reason or "").lower()
    if "timeout" in r or "timed out" in r:
        return "INFERENCE_TIMEOUT"
    if "memory" in r:
        return "OUT_OF_MEMORY"
    return "INFERENCE_ERROR"


def _handle_notification(note: dict) -> None:
    # inferenceId chính là job_id ta truyền cho invoke_endpoint_async.
    job_id = note.get("inferenceId")
    invocation_status = note.get("invocationStatus")

    if not job_id:
        log.error(json.dumps({"error": "notification thiếu inferenceId", "note": note}))
        return

    log.info(json.dumps({"job_id": job_id, "event": "nhận_notification",
                         "invocation_status": invocation_status}))

    # ---- Nhánh thất bại ----
    if invocation_status != "Completed":
        reason = note.get("failureReason", "unknown")
        updated = update_job_if_not_terminal(job_id, {
            "status": "failed",
            "error_code": _map_failure(reason),
            "error_message": str(reason)[:500],
            "completed_at": "now()",
        })
        log.info(json.dumps({"job_id": job_id, "event": "đánh_dấu_failed",
                             "duplicate": updated is None}))
        return

    # ---- Nhánh thành công ----
    # include_inference_response_in được bật, nên response THƯỜNG nằm sẵn
    # trong notification. Nhưng response lớn sẽ bị lược bỏ, nên vẫn phải
    # có nhánh đọc từ S3. Đừng bỏ nhánh fallback.
    result = None
    inline = note.get("responseBody") or note.get("inferenceResponse")
    if inline:
        try:
            result = json.loads(inline) if isinstance(inline, str) else inline
        except (json.JSONDecodeError, TypeError):
            result = None

    if result is None:
        loc = (note.get("responseParameters") or {}).get("outputLocation")
        if not loc:
            update_job_if_not_terminal(job_id, {
                "status": "failed", "error_code": "CALLBACK_ERROR",
                "error_message": "notification không có response lẫn outputLocation",
                "completed_at": "now()",
            })
            return
        result = _read_output(loc)

    if result is None:
        update_job_if_not_terminal(job_id, {
            "status": "failed", "error_code": "CALLBACK_ERROR",
            "error_message": "không đọc được output từ S3", "completed_at": "now()",
        })
        return

    # Container tự báo failed (payload sai, ảnh hỏng) dù HTTP 200.
    if result.get("status") == "failed":
        update_job_if_not_terminal(job_id, {
            "status": "failed",
            "error_code": result.get("error_code", "INFERENCE_ERROR"),
            "error_message": str(result.get("error_message", ""))[:500],
            "completed_at": "now()",
        })
        return

    patch = {
        "status": "completed",
        "raw_output": result.get("raw_output"),
        "parsed_answer": result.get("parsed_answer"),
        "parse_status": result.get("parse_status"),
        "model_version": result.get("model_version"),
        "prompt_version": result.get("prompt_version"),
        "parser_version": result.get("parser_version"),
        "engine_config": result.get("engine_config"),
        "generation_config": result.get("generation_config"),
        "prompt_tokens": result.get("prompt_tokens"),
        "output_tokens": result.get("output_tokens"),
        "finish_reason": result.get("finish_reason"),
        "timings_ms": result.get("timings_ms"),
        "output_s3_uri": (note.get("responseParameters") or {}).get("outputLocation"),
        "completed_at": "now()",
    }
    updated = update_job_if_not_terminal(job_id, patch)

    log.info(json.dumps({
        "job_id": job_id,
        "event": "đánh_dấu_completed" if updated else "bỏ_qua_vì_trùng",
        "duplicate": updated is None,
        "answer": result.get("parsed_answer"),
    }))


def handler(event, context):
    for record in event.get("Records", []):
        try:
            note = json.loads(record["Sns"]["Message"])
            _handle_notification(note)
        except Exception:
            log.exception(json.dumps({"error": "xử lý SNS record lỗi"}))
            raise    # Lambda retry, rồi DLQ
    return {"ok": True}
```

> **`duplicate: updated is None` là một dòng log đáng giá.** Sprint 3 sẽ đếm nó để chứng minh "duplicate-inference rate = 0" trong `reliability-test.md` (S3-A4). Đây là bằng chứng trực tiếp cho tiêu chí thành công số 3 của proposal.

### 8.7. Terraform module orchestration

**File: `infrastructure/modules/orchestration/main.tf`**

```hcl
variable "project_name"         { type = string }
variable "environment"          { type = string }
variable "artifacts_bucket"     { type = string }
variable "artifacts_bucket_arn" { type = string }
variable "endpoint_name"        { type = string }
variable "supabase_url"              { type = string }
variable "supabase_service_role_key" { type = string, sensitive = true }
variable "supabase_anon_key"         { type = string, sensitive = true }
variable "invocation_timeout_seconds" { type = number }
variable "log_retention_days"         { type = number, default = 14 }

locals { prefix = "${var.project_name}-${var.environment}" }

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# ---------------------------------------------------------------------
# Secrets. Không bao giờ để key Supabase trong biến môi trường của Lambda:
# chúng hiện nguyên văn trong GetFunctionConfiguration.
# ---------------------------------------------------------------------
resource "aws_secretsmanager_secret" "supabase" {
  name                    = "${local.prefix}/supabase"
  recovery_window_in_days = 0     # dev: destroy là xóa ngay, không giữ 30 ngày
}

resource "aws_secretsmanager_secret_version" "supabase" {
  secret_id = aws_secretsmanager_secret.supabase.id
  secret_string = jsonencode({
    url              = var.supabase_url
    service_role_key = var.supabase_service_role_key
    anon_key         = var.supabase_anon_key
  })
}

# ---------------------------------------------------------------------
# SNS
# ---------------------------------------------------------------------
resource "aws_sns_topic" "success" { name = "${local.prefix}-inference-success" }
resource "aws_sns_topic" "error"   { name = "${local.prefix}-inference-error" }

# ---------------------------------------------------------------------
# Lambda layer: finchart contract dùng chung
# ---------------------------------------------------------------------
data "archive_file" "layer" {
  type        = "zip"
  source_dir  = "${path.root}/../build/layer"     # do scripts/build-lambda-layer.sh sinh ra
  output_path = "${path.root}/../build/layer.zip"
}

resource "aws_lambda_layer_version" "finchart" {
  layer_name          = "${local.prefix}-finchart-contract"
  filename            = data.archive_file.layer.output_path
  source_code_hash    = data.archive_file.layer.output_base64sha256
  compatible_runtimes = ["python3.12"]
}

# ---------------------------------------------------------------------
# IAM chung cho Lambda
# ---------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals { type = "Service", identifiers = ["lambda.amazonaws.com"] }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${local.prefix}-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "lambda" {
  statement {
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:*"]
  }
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.supabase.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${var.artifacts_bucket_arn}/*"]
  }
  statement {
    # Chỉ ĐÚNG endpoint này. Không phải "*".
    actions   = ["sagemaker:InvokeEndpointAsync"]
    resources = ["arn:aws:sagemaker:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:endpoint/${var.endpoint_name}"]
  }
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.dlq.arn]
  }
}

resource "aws_iam_role_policy" "lambda" {
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}

# ---------------------------------------------------------------------
# DLQ. Không có nó, một result-handler hỏng = kết quả bốc hơi không dấu vết.
# ---------------------------------------------------------------------
resource "aws_sqs_queue" "dlq" {
  name                      = "${local.prefix}-lambda-dlq"
  message_retention_seconds = 1209600     # 14 ngày
}

# ---------------------------------------------------------------------
# Lambda functions
# ---------------------------------------------------------------------
locals {
  lambdas = {
    "create-job" = {
      timeout = 30, memory = 256
      env = { ARTIFACTS_BUCKET = var.artifacts_bucket }
    }
    "submit-job" = {
      timeout = 60, memory = 256
      env = {
        ARTIFACTS_BUCKET           = var.artifacts_bucket
        ENDPOINT_NAME              = var.endpoint_name
        INVOCATION_TIMEOUT_SECONDS = tostring(var.invocation_timeout_seconds)
      }
    }
    "result-handler" = {
      timeout = 60, memory = 256
      env = { ARTIFACTS_BUCKET = var.artifacts_bucket }
    }
  }
}

data "archive_file" "lambda" {
  for_each    = local.lambdas
  type        = "zip"
  output_path = "${path.root}/../build/${each.key}.zip"

  source_dir = "${path.root}/../build/lambdas/${each.key}"
  # build/lambdas/<name>/ do scripts/build-lambdas.sh sinh ra: handler.py
  # cộng với common/supabase_client.py copy vào.
}

resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.lambdas
  name              = "/aws/lambda/${local.prefix}-${each.key}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "fn" {
  for_each = local.lambdas

  function_name    = "${local.prefix}-${each.key}"
  role             = aws_iam_role.lambda.arn
  handler          = "handler.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.lambda[each.key].output_path
  source_code_hash = data.archive_file.lambda[each.key].output_base64sha256
  timeout          = each.value.timeout
  memory_size      = each.value.memory
  layers           = [aws_lambda_layer_version.finchart.arn]

  environment {
    variables = merge(each.value.env, {
      SUPABASE_SECRET_ARN = aws_secretsmanager_secret.supabase.arn
      LOG_LEVEL           = "INFO"
    })
  }

  dead_letter_config { target_arn = aws_sqs_queue.dlq.arn }

  depends_on = [aws_cloudwatch_log_group.lambda]
}

# ---------------------------------------------------------------------
# create-job: Function URL
# ---------------------------------------------------------------------
resource "aws_lambda_function_url" "create_job" {
  function_name      = aws_lambda_function.fn["create-job"].function_name
  authorization_type = "NONE"     # tự verify JWT Supabase trong handler

  cors {
    allow_origins = ["*"]         # Sprint 3: siết về origin thật
    allow_methods = ["POST"]
    allow_headers = ["content-type", "authorization"]
    max_age       = 3600
  }
}

# ---------------------------------------------------------------------
# submit-job: kích hoạt bởi S3
# ---------------------------------------------------------------------
resource "aws_lambda_permission" "s3_invoke" {
  statement_id  = "AllowS3Invoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["submit-job"].function_name
  principal     = "s3.amazonaws.com"
  source_arn    = var.artifacts_bucket_arn
  # source_account chặn "confused deputy": bucket cùng tên ở account khác
  # không thể gọi Lambda của bạn.
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_s3_bucket_notification" "uploads" {
  bucket = var.artifacts_bucket

  lambda_function {
    lambda_function_arn = aws_lambda_function.fn["submit-job"].arn
    events              = ["s3:ObjectCreated:*"]
    # filter_prefix LÀ BẮT BUỘC. Thiếu nó, mọi PutObject -- kể cả payloads/
    # do chính submit-job ghi -- sẽ kích hoạt lại chính nó. Vòng lặp vô hạn,
    # tính tiền theo giây.
    filter_prefix = "uploads/"
  }

  depends_on = [aws_lambda_permission.s3_invoke]
}

# ---------------------------------------------------------------------
# result-handler: kích hoạt bởi SNS (cả hai topic)
# ---------------------------------------------------------------------
resource "aws_lambda_permission" "sns_invoke" {
  for_each      = { success = aws_sns_topic.success.arn, error = aws_sns_topic.error.arn }
  statement_id  = "AllowSNSInvoke-${each.key}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["result-handler"].function_name
  principal     = "sns.amazonaws.com"
  source_arn    = each.value
}

resource "aws_sns_topic_subscription" "result" {
  for_each  = { success = aws_sns_topic.success.arn, error = aws_sns_topic.error.arn }
  topic_arn = each.value
  protocol  = "lambda"
  endpoint  = aws_lambda_function.fn["result-handler"].arn
}

output "success_topic_arn" { value = aws_sns_topic.success.arn }
output "error_topic_arn"   { value = aws_sns_topic.error.arn }
output "create_job_url"    { value = aws_lambda_function_url.create_job.function_url }
output "dlq_url"           { value = aws_sqs_queue.dlq.url }
```

**File: `scripts/build-lambdas.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf build/lambdas
for fn in create-job submit-job result-handler; do
  dest="build/lambdas/${fn}"
  mkdir -p "$dest"
  cp "lambdas/${fn}/handler.py" "$dest/"
  cp lambdas/common/supabase_client.py "$dest/"
  # finchart/ đến từ layer, không copy vào đây.
done
echo "==> build/lambdas sẵn sàng"
```

### 8.8. Phụ thuộc vòng và cách gỡ

SNS topic cần tồn tại trước `endpoint_configuration`, nhưng `orchestration` cần `endpoint_name` cho IAM policy. Giải bằng cách để `orchestration` chỉ nhận **tên** endpoint (chuỗi tính được từ locals), không nhận resource.

**File: `infrastructure/main.tf`**

```hcl
locals {
  # Tính trước tên endpoint để cắt vòng phụ thuộc giữa
  # orchestration (cần tên cho IAM) và inference (cần SNS ARN).
  endpoint_name = "${var.project_name}-${var.environment}-vlm-async"
}

module "storage" {
  source                  = "./modules/storage"
  project_name            = var.project_name
  environment             = var.environment
  artifact_retention_days = var.artifact_retention_days
}

module "registry" {
  source       = "./modules/registry"
  project_name = var.project_name
  environment  = var.environment
}

module "orchestration" {
  source                    = "./modules/orchestration"
  project_name              = var.project_name
  environment               = var.environment
  artifacts_bucket          = module.storage.artifacts_bucket
  artifacts_bucket_arn      = module.storage.artifacts_bucket_arn
  endpoint_name             = local.endpoint_name          # tên, không phải resource
  supabase_url              = var.supabase_url
  supabase_service_role_key = var.supabase_service_role_key
  supabase_anon_key         = var.supabase_anon_key
  invocation_timeout_seconds = var.invocation_timeout_seconds
}

module "inference" {
  source               = "./modules/inference"
  project_name         = var.project_name
  environment          = var.environment
  image_uri            = "${module.registry.repository_url}:${var.image_tag}"
  models_bucket        = module.storage.models_bucket
  models_bucket_arn    = module.storage.models_bucket_arn
  artifacts_bucket     = module.storage.artifacts_bucket
  artifacts_bucket_arn = module.storage.artifacts_bucket_arn
  model_s3_prefix      = var.model_s3_prefix
  instance_type        = var.instance_type
  success_topic_arn    = module.orchestration.success_topic_arn
  error_topic_arn      = module.orchestration.error_topic_arn
  max_pixels           = var.max_pixels

  container_startup_health_check_timeout_in_seconds = var.container_startup_health_check_timeout_in_seconds
  model_data_download_timeout_in_seconds            = var.model_data_download_timeout_in_seconds
  volume_size_in_gb                                 = var.volume_size_in_gb
  max_concurrent_invocations_per_instance           = var.max_concurrent_invocations_per_instance
  max_instance_count                                = var.max_instance_count
}
```

Thêm vào `variables.tf`:

```hcl
variable "image_tag" {
  type        = string
  description = "Tag image inference trong ECR. Dùng git SHA, KHÔNG dùng 'latest' -- 'latest' khiến Terraform không thấy image đã đổi và endpoint sẽ không update."
}

variable "max_pixels" { type = number, default = 1003520 }   # 1280*28*28
```

**File: `infrastructure/outputs.tf`**

```hcl
output "create_job_url"    { value = module.orchestration.create_job_url }
output "endpoint_name"     { value = module.inference.endpoint_name }
output "artifacts_bucket"  { value = module.storage.artifacts_bucket }
output "models_bucket"     { value = module.storage.models_bucket }
output "ecr_repository"    { value = module.registry.repository_url }
output "success_topic_arn" { value = module.orchestration.success_topic_arn }
output "error_topic_arn"   { value = module.orchestration.error_topic_arn }
output "dlq_url"           { value = module.orchestration.dlq_url }

output "smoke_test_env" {
  description = "Xuất ra shell rồi chạy tests/integration"
  value = <<-EOT
    export FINCHART_API_URL="${module.orchestration.create_job_url}"
    export FINCHART_ARTIFACTS_BUCKET="${module.storage.artifacts_bucket}"
    export FINCHART_ENDPOINT_NAME="${module.inference.endpoint_name}"
  EOT
}
```

### 8.9. Apply

```bash
./scripts/build-lambda-layer.sh
./scripts/build-lambdas.sh

export TF_VAR_supabase_service_role_key="eyJ..."
export TF_VAR_supabase_anon_key="eyJ..."

cd infrastructure
terraform init
terraform validate
terraform plan -var="image_tag=$(git rev-parse --short HEAD)" -out=tfplan
terraform apply tfplan     # tạo endpoint mất 15-30 phút, kiên nhẫn
```

Theo dõi endpoint ở cửa sổ khác:

```bash
watch -n 30 'aws sagemaker describe-endpoint \
  --endpoint-name finchart-vlm-dev-vlm-async \
  --query "{Status:EndpointStatus,Reason:FailureReason}" --output table'
```

---

## 9. T8 — API spec (S2-A6)

**File: `api/openapi.yaml`**

```yaml
openapi: 3.1.0
info:
  title: FinChart VLM Inference API
  version: 1.0.0
  description: |
    Async API cho hỏi đáp biểu đồ tài chính.

    Ghi đi qua AWS Lambda; đọc đi thẳng vào Supabase (PostgREST + Realtime,
    bảo vệ bằng RLS). Sự bất đối xứng đó là có chủ ý: xem docs/adr/001.

    Luồng:
      1. POST /jobs               -> job_id + presigned upload_url
      2. PUT <upload_url>         -> ảnh lên S3 (upload chính là tín hiệu submit)
      3. Subscribe Supabase Realtime trên jobs, hoặc poll GET /rest/v1/jobs

servers:
  - url: https://<lambda-function-url>
    description: create-job Lambda Function URL
  - url: https://<project-ref>.supabase.co
    description: Supabase (chỉ đọc, RLS bảo vệ)

paths:
  /jobs:
    post:
      summary: Tạo job, nhận URL upload
      description: |
        Idempotent. Cùng ảnh + câu hỏi + prompt version -> cùng job_id,
        không sinh inference mới.
      security: [{ supabaseAuth: [] }]
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/CreateJobRequest' }
            examples:
              multiple_choice:
                value:
                  question: "Which quarter had the highest revenue?"
                  question_type: "multiple_choice"
                  choices: ["Q1 2023", "Q2 2023", "Q3 2023", "Q4 2023"]
                  image_sha256: "3b1f...64hex"
                  image_content_type: "image/png"
                  image_bytes: 245678
      responses:
        '201':
          description: Job mới. PUT ảnh lên upload_url trong 15 phút.
          content:
            application/json:
              schema: { $ref: '#/components/schemas/CreateJobResponse' }
        '200':
          description: |
            Trùng. upload_url là null -- đừng upload lại. Truy vấn job_id
            để lấy kết quả đã có.
          content:
            application/json:
              schema: { $ref: '#/components/schemas/CreateJobResponse' }
        '400': { description: Validation lỗi }
        '401': { description: Token thiếu hoặc sai }

  /rest/v1/jobs:
    get:
      summary: Truy vấn job (Supabase PostgREST)
      description: |
        Gọi thẳng Supabase, không qua AWS. RLS đảm bảo chỉ thấy job của mình.
        Ví dụ: GET /rest/v1/jobs?id=eq.<uuid>&select=status,parsed_answer,timings_ms
      security: [{ supabaseAuth: [] }]
      parameters:
        - { name: id, in: query, schema: { type: string }, example: "eq.<uuid>" }
        - { name: select, in: query, schema: { type: string }, example: "*" }
      responses:
        '200':
          description: Danh sách job
          content:
            application/json:
              schema:
                type: array
                items: { $ref: '#/components/schemas/Job' }

components:
  securitySchemes:
    supabaseAuth:
      type: http
      scheme: bearer
      bearerFormat: JWT
      description: Access token của Supabase Auth

  schemas:
    CreateJobRequest:
      type: object
      required: [question, question_type, image_sha256, image_content_type, image_bytes]
      properties:
        question:           { type: string, minLength: 1, maxLength: 2000 }
        question_type:      { type: string, enum: [true_false, multiple_choice, qa] }
        choices:            { type: array, items: { type: string }, minItems: 2, maxItems: 8 }
        image_sha256:       { type: string, pattern: '^[a-f0-9]{64}$' }
        image_content_type: { type: string, enum: [image/png, image/jpeg, image/webp] }
        image_bytes:        { type: integer, minimum: 1, maximum: 10485760 }

    CreateJobResponse:
      type: object
      properties:
        job_id:            { type: string, format: uuid }
        status:            { type: string, enum: [pending, submitted, processing, completed, failed] }
        duplicate:         { type: boolean }
        upload_url:        { type: [string, 'null'], description: 'Presigned PUT. null khi duplicate.' }
        upload_expires_at: { type: [string, 'null'], format: date-time }

    Job:
      type: object
      properties:
        id:            { type: string, format: uuid }
        status:        { type: string, enum: [pending, submitted, processing, completed, failed] }
        question:      { type: string }
        question_type: { type: string }
        parsed_answer: { type: [string, 'null'] }
        raw_output:    { type: [string, 'null'] }
        parse_status:  { type: [string, 'null'], enum: [ok, recovered, unparseable, null] }
        error_code:    { type: [string, 'null'] }
        error_message: { type: [string, 'null'] }
        model_version: { type: string }
        prompt_version:{ type: string }
        timings_ms:    { type: [object, 'null'] }
        created_at:    { type: string, format: date-time }
        submitted_at:  { type: [string, 'null'], format: date-time }
        completed_at:  { type: [string, 'null'], format: date-time }
```

---

## 10. T9 — Integration tests (S2-A7)

**File: `tests/integration/conftest.py`**

```python
import hashlib
import io
import os
import time

import pytest
import requests
from PIL import Image, ImageDraw


@pytest.fixture(scope="session")
def api_url():
    url = os.environ.get("FINCHART_API_URL")
    if not url:
        pytest.skip("Chưa set FINCHART_API_URL (lấy từ terraform output)")
    return url.rstrip("/")


@pytest.fixture(scope="session")
def supabase():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_ANON_KEY")
    if not (url and key):
        pytest.skip("Chưa set SUPABASE_URL / SUPABASE_ANON_KEY")
    return {"url": url.rstrip("/"), "anon_key": key}


@pytest.fixture(scope="session")
def user_token(supabase):
    """Đăng nhập bằng user test. Tạo sẵn trong Supabase Dashboard."""
    r = requests.post(
        f"{supabase['url']}/auth/v1/token?grant_type=password",
        headers={"apikey": supabase["anon_key"], "Content-Type": "application/json"},
        json={"email": os.environ["TEST_USER_EMAIL"],
              "password": os.environ["TEST_USER_PASSWORD"]},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def make_chart(seed: int = 0) -> tuple[bytes, str]:
    """Biểu đồ cột tổng hợp. Mỗi seed cho một ảnh khác nhau => hash khác =>
    idempotency key khác. Cần thiết để test độc lập với nhau."""
    img = Image.new("RGB", (640, 480), "white")
    d = ImageDraw.Draw(img)
    values = [(i * 37 + seed * 13) % 100 + 20 for i in range(4)]
    for i, v in enumerate(values):
        d.rectangle([60 + i * 130, 420 - v * 3, 160 + i * 130, 420], fill="steelblue")
        d.text((70 + i * 130, 430), f"Q{i+1}", fill="black")
        d.text((70 + i * 130, 400 - v * 3), str(v), fill="black")
    d.text((60, 20), f"Revenue by Quarter (test seed {seed})", fill="black")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest()


def poll_job(supabase, token, job_id, timeout=1800, interval=15):
    """Chờ job về trạng thái cuối.

    Timeout mặc định 30 phút -- nghe rất dài, nhưng cold start từ 0 instance
    tốn 8-12 phút và đó là hành vi ĐÚNG của kiến trúc scale-to-zero, không
    phải lỗi. Đặt timeout ngắn hơn là bạn đang test sai thứ.
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = requests.get(
            f"{supabase['url']}/rest/v1/jobs",
            params={"id": f"eq.{job_id}", "select": "*"},
            headers={"apikey": supabase["anon_key"], "Authorization": f"Bearer {token}"},
            timeout=10,
        )
        r.raise_for_status()
        rows = r.json()
        assert rows, f"Không thấy job {job_id} (RLS chặn?)"
        job = rows[0]
        if job["status"] != last:
            print(f"  [{int(time.time() % 10000)}s] {job['status']}")
            last = job["status"]
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(interval)
    raise TimeoutError(f"Job {job_id} kẹt ở {last} sau {timeout}s")
```

**File: `tests/integration/test_happy_path.py`**

```python
import requests

from conftest import make_chart, poll_job


def test_happy_path(api_url, supabase, user_token):
    """Luồng đầy đủ: tạo job -> upload -> S3 event -> SageMaker -> SNS -> Supabase."""
    image, sha = make_chart(seed=1)

    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}", "Content-Type": "application/json"},
        json={
            "question": "What is the value for Q1?",
            "question_type": "qa",
            "image_sha256": sha,
            "image_content_type": "image/png",
            "image_bytes": len(image),
        },
        timeout=30,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["duplicate"] is False
    assert body["upload_url"]
    job_id = body["job_id"]

    # Upload chính là tín hiệu submit -- không có lời gọi "submit" nào.
    up = requests.put(body["upload_url"], data=image,
                      headers={"Content-Type": "image/png"}, timeout=60)
    assert up.status_code == 200, up.text

    job = poll_job(supabase, user_token, job_id)

    assert job["status"] == "completed", f"failed: {job.get('error_code')} {job.get('error_message')}"
    assert job["parsed_answer"] is not None
    assert job["raw_output"]
    assert job["parse_status"] in ("ok", "recovered")

    # Trace phải đầy đủ -- đây là mục tiêu cụ thể số 6 của proposal.
    assert job["inference_id"] == job_id, "correlation hỏng: inference_id phải bằng job id"
    assert job["model_version"]
    assert job["prompt_version"]
    assert job["timings_ms"] and job["timings_ms"].get("inference", 0) > 0
    assert job["submitted_at"] and job["completed_at"]
    assert job["input_s3_uri"].startswith("s3://")
    assert job["output_s3_uri"].startswith("s3://")


def test_idempotency_same_payload(api_url, supabase, user_token):
    """Gửi lại cùng payload -> cùng job_id, KHÔNG có inference thứ hai."""
    image, sha = make_chart(seed=2)
    payload = {
        "question": "What is the value for Q2?",
        "question_type": "qa",
        "image_sha256": sha,
        "image_content_type": "image/png",
        "image_bytes": len(image),
    }
    h = {"Authorization": f"Bearer {user_token}", "Content-Type": "application/json"}

    r1 = requests.post(f"{api_url}/jobs", headers=h, json=payload, timeout=30)
    assert r1.status_code == 201
    j1 = r1.json()
    requests.put(j1["upload_url"], data=image, headers={"Content-Type": "image/png"}, timeout=60)

    # Gửi lại NGAY, lúc job còn đang chạy.
    r2 = requests.post(f"{api_url}/jobs", headers=h, json=payload, timeout=30)
    assert r2.status_code == 200
    j2 = r2.json()

    assert j2["duplicate"] is True
    assert j2["job_id"] == j1["job_id"]
    assert j2["upload_url"] is None, "job trùng không được cấp URL upload mới"

    job = poll_job(supabase, user_token, j1["job_id"])
    assert job["status"] == "completed"


def test_validation_rejects_bad_input(api_url, user_token):
    h = {"Authorization": f"Bearer {user_token}", "Content-Type": "application/json"}
    base = {"question": "test?", "question_type": "qa", "image_sha256": "a" * 64,
            "image_content_type": "image/png", "image_bytes": 1000}

    bad = [
        ({**base, "question": ""},                          "question rỗng"),
        ({**base, "question_type": "essay"},                "question_type sai"),
        ({**base, "image_sha256": "xyz"},                   "sha256 sai định dạng"),
        ({**base, "image_content_type": "application/pdf"}, "content type không hỗ trợ"),
        ({**base, "image_bytes": 50_000_000},               "ảnh quá lớn"),
        ({**base, "question_type": "multiple_choice"},      "multiple_choice thiếu choices"),
        ({**base, "question_type": "multiple_choice", "choices": ["chỉ một"]}, "chỉ 1 lựa chọn"),
    ]
    for payload, label in bad:
        r = requests.post(f"{api_url}/jobs", headers=h, json=payload, timeout=15)
        assert r.status_code == 400, f"{label}: đáng lẽ 400, nhận {r.status_code}"


def test_requires_auth(api_url):
    r = requests.post(f"{api_url}/jobs", json={"question": "x"}, timeout=15)
    assert r.status_code == 401

    r = requests.post(f"{api_url}/jobs",
                      headers={"Authorization": "Bearer rác"},
                      json={"question": "x"}, timeout=15)
    assert r.status_code == 401
```

**File: `tests/integration/test_rls.py`**

```python
"""RLS chỉ được chứng minh bằng phản chứng: user A KHÔNG thấy job của user B."""
import os

import pytest
import requests

from conftest import make_chart


@pytest.fixture(scope="session")
def second_user_token(supabase):
    email = os.environ.get("TEST_USER2_EMAIL")
    pw = os.environ.get("TEST_USER2_PASSWORD")
    if not (email and pw):
        pytest.skip("Cần TEST_USER2_EMAIL / TEST_USER2_PASSWORD")
    r = requests.post(
        f"{supabase['url']}/auth/v1/token?grant_type=password",
        headers={"apikey": supabase["anon_key"]},
        json={"email": email, "password": pw}, timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def test_user_cannot_read_other_users_job(api_url, supabase, user_token, second_user_token):
    image, sha = make_chart(seed=99)
    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "bí mật?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(image)},
        timeout=30,
    )
    assert r.status_code == 201
    job_id = r.json()["job_id"]

    # User B truy vấn job của user A -> phải rỗng, KHÔNG phải 403.
    # RLS lọc hàng chứ không từ chối request; rỗng mới là kết quả đúng.
    r2 = requests.get(
        f"{supabase['url']}/rest/v1/jobs",
        params={"id": f"eq.{job_id}", "select": "*"},
        headers={"apikey": supabase["anon_key"], "Authorization": f"Bearer {second_user_token}"},
        timeout=10,
    )
    assert r2.status_code == 200
    assert r2.json() == [], "RLS THỦNG: user B đọc được job của user A"


def test_anon_cannot_read_jobs(supabase):
    r = requests.get(
        f"{supabase['url']}/rest/v1/jobs",
        params={"select": "*"},
        headers={"apikey": supabase["anon_key"]},
        timeout=10,
    )
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert r.json() == [], "RLS THỦNG: anon đọc được jobs"
```

```bash
eval "$(cd infrastructure && terraform output -raw smoke_test_env)"
export SUPABASE_URL="https://xxx.supabase.co"
export SUPABASE_ANON_KEY="eyJ..."
export TEST_USER_EMAIL="test@example.com"
export TEST_USER_PASSWORD="..."

pytest tests/integration -v -s     # -s để thấy tiến trình poll
```

---

## 11. T10 — Deployment guide (S2-A8)

**File: `docs/deployment-guide.md`**

````markdown
# Deployment Guide

Từ số 0 đến một job chạy được. Lần đầu mất khoảng 2 tiếng, phần lớn là chờ.

## Prerequisites

| Thứ | Version | Kiểm tra |
|---|---|---|
| AWS CLI | ≥ 2.15 | `aws sts get-caller-identity` |
| Terraform | ≥ 1.6 | `terraform version` |
| Docker + NVIDIA runtime | | `docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu22.04 nvidia-smi` |
| Supabase CLI | ≥ 1.200 | `supabase --version` |
| Python | 3.12 | `python --version` |
| Service quota GPU | ≥ 1 | xem dưới |

### Quota — kiểm tra trước tiên

```bash
aws service-quotas list-service-quotas --service-code sagemaker \
  --query "Quotas[?contains(QuotaName,'g5.2xlarge')].[QuotaName,Value]" --output table
```

Tìm dòng `ml.g5.2xlarge for asynchronous inference endpoint usage`. Nếu Value = 0,
request tăng và **đợi duyệt trước khi đi tiếp**. Có thể mất vài ngày.

## Secrets

| Secret | Lấy ở đâu | Đi đâu |
|---|---|---|
| `service_role_key` | Supabase Dashboard → Settings → API | AWS Secrets Manager (Terraform ghi) |
| `anon_key` | cùng chỗ | AWS Secrets Manager + web client |
| AWS credentials | IAM user/SSO | `~/.aws/credentials` |

```bash
export TF_VAR_supabase_url="https://xxx.supabase.co"
export TF_VAR_supabase_service_role_key="eyJ..."
export TF_VAR_supabase_anon_key="eyJ..."
```

**Không bao giờ commit ba giá trị này.** `service_role_key` bỏ qua toàn bộ RLS.

## Các bước

### 1. Bootstrap state (một lần)
```bash
cd infrastructure/bootstrap && terraform init && terraform apply
# Dán backend config vào infrastructure/providers.tf
```

### 2. Supabase migrations
```bash
supabase link --project-ref <ref>
supabase db push --dry-run && supabase db push
supabase migration list       # local == remote
```

### 3. Storage + registry
```bash
cd infrastructure && terraform init
terraform apply -target=module.storage -target=module.registry
```

### 4. Model lên S3 (~40 phút)
```bash
MODELS_BUCKET=$(terraform output -raw models_bucket)
huggingface-cli download Qwen/Qwen2.5-VL-7B-Instruct --revision <hash> \
  --local-dir ./models/qwen2.5-vl-7b-instruct
aws s3 sync ./models/qwen2.5-vl-7b-instruct/ "s3://${MODELS_BUCKET}/models/qwen2.5-vl-7b-instruct/"
```

### 5. Build + push image (~30 phút lần đầu)
```bash
./scripts/build-image.sh $(cd infrastructure && terraform output -raw ecr_repository | cut -d/ -f2)
```

### 6. Deploy phần còn lại (~30 phút, chờ endpoint)
```bash
./scripts/build-lambda-layer.sh && ./scripts/build-lambdas.sh
cd infrastructure
terraform plan -var="image_tag=$(git rev-parse --short HEAD)" -out=tfplan
terraform apply tfplan
```

### 7. Smoke test
```bash
eval "$(terraform output -raw smoke_test_env)"
pytest ../tests/integration/test_happy_path.py -v -s
```

**Request đầu tiên mất 8–12 phút.** Đó là cold start từ 0 instance, và là hành vi
đúng của thiết kế scale-to-zero. Không phải lỗi.

## Teardown

```bash
# Chỉ thu hồi GPU, giữ nguyên dữ liệu (dùng hàng ngày):
terraform destroy -target=module.inference

# Xóa sạch mọi thứ trừ model:
terraform destroy
# Bucket models có force_destroy = false nên sẽ không bị xóa. Có chủ ý:
# nó chứa 16GB mà bạn phải mất 40 phút upload lại.
```

## Kiểm tra sức khỏe

```bash
aws sagemaker describe-endpoint --endpoint-name $(terraform output -raw endpoint_name) \
  --query "{Status:EndpointStatus,Reason:FailureReason}"

# Instance hiện tại (0 = đã ngủ, đúng như thiết kế)
aws application-autoscaling describe-scalable-targets --service-namespace sagemaker \
  --query "ScalableTargets[0].{Min:MinCapacity,Max:MaxCapacity}"

# DLQ phải rỗng
aws sqs get-queue-attributes --queue-url $(terraform output -raw dlq_url) \
  --attribute-names ApproximateNumberOfMessages
```
````

---

## 12. Cổng Go/No-Go cuối Sprint 2

| # | Điều kiện | Bằng chứng | ☐ |
|---|---|---|---|
| 1 | `terraform validate` + `plan` sạch | plan output | ☐ |
| 2 | Migrations apply được trên project sạch | `supabase migration list` | ☐ |
| 3 | Container build và pass /ping local | log 503→200 | ☐ |
| 4 | Endpoint `InService` | `describe-endpoint` | ☐ |
| 5 | Happy path xanh | `pytest test_happy_path.py` | ☐ |
| 6 | Job trùng không tạo inference mới | `test_idempotency_same_payload` | ☐ |
| 7 | `inference_id == job_id` trong DB | assert trong happy path | ☐ |
| 8 | Trace đầy đủ (model/prompt version, timings) | job record | ☐ |
| 9 | RLS chặn cross-user | `test_rls.py` | ☐ |
| 10 | Validation chặn 7 loại input xấu | `test_validation` | ☐ |
| 11 | State machine chặn chuyển sai | SQL test T1 | ☐ |
| 12 | DLQ tồn tại và rỗng | `get-queue-attributes` | ☐ |
| 13 | Endpoint scale về 0 khi rảnh | describe-scalable-targets sau 30 phút | ☐ |
| 14 | Container == baseline trên cùng input | so tay 3 sample | ☐ |

**Go:** 1–10 xanh. **Adjust:** 11–14 đỏ thì bù ở Sprint 3, nhưng 1–10 là bắt buộc.
**No-Go:** hàng 4 hoặc 5 đỏ → Sprint 3 chỉ làm luồng lõi, bỏ hết dashboard và tính năng mở rộng.

---

## 13. Lịch 2 tuần

| Ngày | Việc | Ra cái gì |
|---|---|---|
| 1 | T1 Supabase schema + trigger + RLS + RPC | S2-A2, SQL test đỏ đúng chỗ |
| 2 | T2 bootstrap state, storage, registry | bucket + ECR tồn tại |
| 3–4 | T3 container + test local | S2-A3, đo được load time thật |
| 5 | T4 model lên S3 (chạy nền) + T5 module inference | Terraform SageMaker |
| 6 | T5 apply, chờ endpoint InService | endpoint sống |
| 7–8 | T6 ba Lambda + layer | S2-A4, S2-A5 |
| 9 | T7 orchestration Terraform, apply | luồng thông |
| 10 | Gỡ rối end-to-end lần đầu | job đầu tiên completed |
| 11 | T8 OpenAPI + T9 integration test | S2-A6, S2-A7 |
| 12 | T10 deployment guide + Go/No-Go | S2-A8 |

> Ngày 5 upload model chạy nền trong lúc bạn viết Terraform. 16GB không cần bạn ngồi nhìn.
>
> Ngày 10 dành trọn cho gỡ rối là **có chủ ý**, không phải dự phòng. Job đầu tiên chạy end-to-end sẽ không thông ngay lần đầu. Nếu nó thông, bạn được nghỉ sớm một ngày.

---

## 14. Gỡ rối

### Endpoint kẹt `Creating` rồi `Failed`

```bash
aws sagemaker describe-endpoint --endpoint-name <name> --query FailureReason
aws logs tail /aws/sagemaker/Endpoints/<endpoint-name> --follow
```

| FailureReason chứa | Nguyên nhân | Sửa |
|---|---|---|
| "did not pass the ping health check" | vLLM load lâu hơn timeout | Tăng `container_startup_health_check_timeout_in_seconds` |
| "CannotPullContainerError" | ECR permission hoặc image thiếu | Kiểm tra IAM + `aws ecr describe-images` |
| "Failed to download model data" | `s3_uri` thiếu dấu `/` cuối, hoặc thiếu quyền | Kiểm tra `model_s3_prefix` |
| "OOM" trong container log | model không vừa GPU | Hạ `max_pixels` hoặc `gpu_memory_utilization` |
| Endpoint InService nhưng /invocations luôn 503 | model load hỏng, /ping đang trả 500 | Xem log container tìm traceback |

### Job kẹt `submitted` mãi mãi

Theo thứ tự nghi ngờ giảm dần:

1. **SageMaker execution role thiếu `sns:Publish`.** Đây là thủ phạm số một. Inference chạy xong, kết quả nằm ngoan trong S3, và notification không bao giờ được gửi. Không có lỗi ở đâu cả.
   ```bash
   aws iam get-role-policy --role-name <prefix>-sagemaker-exec --policy-name <...> \
     | grep -A3 sns
   ```
2. **result-handler chưa subscribe.**
   ```bash
   aws sns list-subscriptions-by-topic --topic-arn <success-topic-arn>
   ```
3. **result-handler nổ.**
   ```bash
   aws logs tail /aws/lambda/<prefix>-result-handler --follow --since 1h
   aws sqs receive-message --queue-url <dlq-url>     # xem DLQ
   ```
4. **Endpoint đang cold start.** Chờ 12 phút rồi mới kết luận.

### Job kẹt `pending` mãi mãi

1. **S3 notification chưa gắn:** `aws s3api get-bucket-notification-configuration --bucket <bucket>`
2. **Prefix filter sai:** phải là `uploads/`, khớp với key mà create-job sinh ra.
3. **Client chưa upload.** Kiểm tra `aws s3 ls s3://<bucket>/uploads/`. Nếu rỗng → lỗi ở phía client. Đây chính là ca mà reaper của Sprint 3 sẽ dọn.

### `ValidationError: Endpoint is not in service`

Endpoint đang `Updating` (thường vì bạn vừa push image mới). Chờ. Nếu `max_instance_count = 1` và quota cũng là 1, update sẽ chờ mãi vì SageMaker cần chỗ cho instance mới trước khi giết instance cũ. Đây là lý do nên xin quota = 2.

### Lambda: `Unable to import module 'handler': No module named 'finchart'`

Layer chưa build, hoặc cấu trúc sai. Layer **phải** là `python/finchart/*.py` — thư mục `python/` ở gốc zip là bắt buộc.

```bash
unzip -l build/layer.zip | head
# Phải thấy: python/finchart/contract.py
```

### Lambda: `No module named 'PIL'`

Có ai đó đã thêm import kéo theo PIL vào chuỗi `contract.py` → `config.py` → `types.py`. Chạy lại `scripts/build-lambda-layer.sh` — bước kiểm tra import ở cuối script sẽ chỉ ra thủ phạm.

### Terraform muốn thay endpoint mỗi lần apply

Bạn đang dùng `image_tag = "latest"`. Terraform không nhìn thấy nội dung image, chỉ nhìn chuỗi tag. Dùng git SHA.

---

## 15. Sprint 3 cần gì từ Sprint 2

| Thứ | Dùng vào |
|---|---|
| Endpoint name + ARN | dashboard CloudWatch |
| Log group names | `observability.md` |
| DLQ URL | reliability test |
| Cold start thật (đo lúc job đầu) | `cloud-cost.md`, kịch bản demo |
| Thời gian inference p50/p95 trên cloud | so với baseline Sprint 1 |
| Latency của `test_happy_path` | thiết kế concurrency test |
| Danh sách resource trong `terraform state list` | resource inventory (S3-A5) |
| Dòng log `duplicate: true` từ result-handler | bằng chứng duplicate rate (S3-A4) |
| Trạng thái "kẹt pending" (đã biết là có) | thiết kế reaper (S3-A4) |
