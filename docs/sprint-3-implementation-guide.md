# Sprint 3 — Implementation Guide

## Optimization, Reliability và Demo (Tuần 5–6)

> **Mục tiêu sprint:** Chứng minh hệ thống Sprint 2 **đúng, quan sát được, tái lập được và có chi phí đo được**. Sprint này sinh ra bằng chứng, không sinh ra tính năng.
>
> **Nguyên tắc:** Mọi phát biểu trong báo cáo cuối phải trỏ tới một artifact. "Hệ thống đáng tin cậy" là ý kiến; "6/6 kịch bản lỗi cho đúng trạng thái cuối, log ở `reliability-test.md`" là bằng chứng.

---

## 0. Bản đồ artifact

| ID | File | Task | Nghiệm thu |
|---|---|---|---|
| S3-A6 | `docs/observability.md` | T1 | Trace được một job từ submit đến result |
| S3-A4 | `docs/reliability-test.md` | T2, T4 | Mỗi lỗi → đúng trạng thái cuối, có trace |
| S3-A3 | `docs/functional-benchmark.md` | T3 | Workload thật chạy qua cloud pipeline |
| S3-A5 | `docs/cloud-cost.md` | T6 | Rõ GPU idle/run cost + teardown |
| S3-A1 | `docs/terraform-plan.txt` + evidence | T7 | Không lỗi; inventory khớp kiến trúc |
| S3-A2 | `docs/terraform-destroy-plan.txt` | T7 | Chứng minh thu hồi được hạ tầng GPU |
| S3-A9 | `demo/` + video | T8 | Upload chart → nhận answer end-to-end |
| S3-A7 | `docs/architecture-final.md` | T9 | Khớp tài nguyên Terraform thực tế |
| S3-A8 | `README.md` | T9 | Người khác tái lập được |
| S3-A10 | `docs/final-report.md` | T9 | Đủ làm tài liệu nghiệm thu |

---

## 1. Đầu vào từ Sprint 2

| Giá trị | Điền |
|---|---|
| Endpoint name | ______ |
| Cold start thật (job đầu tiên) | ______ phút |
| Inference p50/p95 trên cloud | ______ / ______ ms |
| Tổng thời gian happy path | ______ |
| Số resource trong `terraform state list` | ______ |
| Trạng thái đã biết là kẹt được | `pending` (client không upload), `submitted` (callback hỏng) |

```bash
cd infrastructure && terraform state list | wc -l
```

---

## 2. T1 — Observability (S3-A6)

### 2.1. Cạm bẫy quyết định cả dashboard

> **Async endpoint KHÔNG publish `Invocations`, `InvocationsPerInstance` và `OverheadLatency`.** Tài liệu AWS nói rõ: bất kỳ metric nào ngoài danh sách async đều không được publish khi endpoint bật async.
>
> Nếu bạn dựng dashboard bằng `Invocations` — phản xạ tự nhiên của mọi người — bạn sẽ nhận **biểu đồ rỗng, không có lỗi, không có cảnh báo**. Rồi mất một buổi chiều tưởng rằng endpoint hỏng.
>
> Metric đếm request của async tên là **`InvocationsProcesssed`** — ba chữ `s`. Đây không phải lỗi đánh máy của guide này, mà là tên thật trong tài liệu AWS.

Danh sách đầy đủ metric async, đã kiểm chứng:

| Metric | Dimension | Đơn vị | Dùng để |
|---|---|---|---|
| `ApproximateBacklogSize` | EndpointName | Count | Backlog — chỉ số chính của proposal |
| `ApproximateBacklogSizePerInstance` | EndpointName | Count | Target tracking autoscale |
| `ApproximateAgeOfOldestRequest` | EndpointName | Seconds | Thời gian chờ hàng đợi |
| `HasBacklogWithoutCapacity` | EndpointName | Count | Đánh thức từ 0 |
| `InvocationsProcesssed` | EndpointName, VariantName | Count | Throughput |
| `InvocationFailures` | EndpointName, VariantName | Count | Error rate |
| `TimeInBacklog` | EndpointName, VariantName | ms | Chờ hàng đợi (chưa tính xử lý) |
| `TotalProcessingTime` | EndpointName, VariantName | ms | End-to-end phía SageMaker |
| `ModelLatency` | EndpointName, VariantName | **Microseconds** | Thời gian model thật |
| `Invocation4XXErrors` / `5XXErrors` | EndpointName, VariantName | Count | Lỗi container |
| `RequestDownloadFailures` | EndpointName, VariantName | Count | Không tải được payload |
| `ResponseUploadFailures` | EndpointName, VariantName | Count | Không ghi được output |
| `NotificationFailures` | EndpointName, VariantName | Count | **SNS không gửi được** |
| `ExpiredRequests` | EndpointName, VariantName | Count | Vượt TTL trong hàng đợi |

> `ModelLatency` tính bằng **microsecond**, còn `TimeInBacklog`/`TotalProcessingTime` tính bằng **millisecond**. Vẽ chung một trục là biểu đồ vô nghĩa. Tách widget.
>
> `NotificationFailures` chính là metric bắt được thủ phạm "job kẹt submitted" của Sprint 2. Cho nó một alarm.

### 2.2. Module observability

**File: `infrastructure/modules/observability/main.tf`**

```hcl
variable "project_name"   { type = string }
variable "environment"    { type = string }
variable "endpoint_name"  { type = string }
variable "variant_name"   { type = string, default = "AllTraffic" }
variable "lambda_names"   { type = map(string) }
variable "dlq_name"       { type = string }
variable "alarm_email"    { type = string, default = "" }
variable "monthly_budget_usd" { type = number, default = 50 }

locals {
  prefix = "${var.project_name}-${var.environment}"
  region = data.aws_region.current.name
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

# ---------------------------------------------------------------------
# Kênh cảnh báo
# ---------------------------------------------------------------------
resource "aws_sns_topic" "alarms" { name = "${local.prefix}-alarms" }

resource "aws_sns_topic_subscription" "alarm_email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
  # Phải bấm xác nhận trong email. Terraform không làm hộ được.
}

# ---------------------------------------------------------------------
# Alarms
# ---------------------------------------------------------------------

# Job kẹt 'submitted' vĩnh viễn thường là do đây. Metric này là thứ duy nhất
# nhìn thấy nó -- job trông vẫn "đang chạy", endpoint vẫn báo khỏe.
resource "aws_cloudwatch_metric_alarm" "notification_failures" {
  alarm_name          = "${local.prefix}-notification-failures"
  alarm_description   = "SageMaker không publish được SNS. Job sẽ kẹt ở 'submitted' mà không có lỗi ở đâu cả. Nghi ngờ đầu tiên: execution role thiếu sns:Publish."
  metric_name         = "NotificationFailures"
  namespace           = "AWS/SageMaker"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { EndpointName = var.endpoint_name, VariantName = var.variant_name }
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "invocation_failures" {
  alarm_name          = "${local.prefix}-invocation-failures"
  metric_name         = "InvocationFailures"
  namespace           = "AWS/SageMaker"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 2
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { EndpointName = var.endpoint_name, VariantName = var.variant_name }
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "stale_backlog" {
  alarm_name          = "${local.prefix}-backlog-too-old"
  alarm_description   = "Request nằm hàng đợi > 20 phút. Cold start bình thường mất ~10 phút, nên đây là dấu hiệu autoscale không đánh thức được endpoint."
  metric_name         = "ApproximateAgeOfOldestRequest"
  namespace           = "AWS/SageMaker"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  threshold           = 1200
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { EndpointName = var.endpoint_name }
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# DLQ có tin = có kết quả đã bốc hơi. Ngưỡng là 0, không phải một con số "chấp nhận được".
resource "aws_cloudwatch_metric_alarm" "dlq_not_empty" {
  alarm_name          = "${local.prefix}-dlq-not-empty"
  alarm_description   = "Lambda đã bỏ cuộc với một message. Có job mất kết quả."
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { QueueName = var.dlq_name }
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each            = var.lambda_names
  alarm_name          = "${local.prefix}-${each.key}-errors"
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { FunctionName = each.value }
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# ---------------------------------------------------------------------
# Budget. GPU chạy quên tắt là cách nhanh nhất phá ngân sách đồ án.
# ---------------------------------------------------------------------
resource "aws_budgets_budget" "monthly" {
  name         = "${local.prefix}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:CostCenter$${var.project_name}"]
  }

  # 50%: chú ý. 80%: hành động. 100% FORECASTED: cảnh báo TRƯỚC khi tiêu hết,
  # đây là ngưỡng thực sự cứu bạn.
  dynamic "notification" {
    for_each = [50, 80]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_sns_topic_arns  = [aws_sns_topic.alarms.arn]
    }
  }

  notification {
    comparison_operator       = "GREATER_THAN"
    threshold                 = 100
    threshold_type            = "PERCENTAGE"
    notification_type         = "FORECASTED"
    subscriber_sns_topic_arns = [aws_sns_topic.alarms.arn]
  }
}

# ---------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------
resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = "${local.prefix}-overview"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "text", x = 0, y = 0, width = 24, height = 2
        properties = {
          markdown = <<-EOT
            # FinChart VLM — ${var.environment}
            Endpoint: `${var.endpoint_name}` · Backlog 0 + instance 0 = **đang ngủ, chi phí $0**. Đó là trạng thái đúng, không phải sự cố.
          EOT
        }
      },
      {
        type = "metric", x = 0, y = 2, width = 12, height = 6
        properties = {
          title  = "Async backlog"
          region = local.region
          period = 60
          metrics = [
            ["AWS/SageMaker", "ApproximateBacklogSize", "EndpointName", var.endpoint_name, { stat = "Maximum" }],
            [".", "ApproximateBacklogSizePerInstance", ".", ".", { stat = "Average" }],
            [".", "HasBacklogWithoutCapacity", ".", ".", { stat = "Average", label = "Có việc mà không có máy" }],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 2, width = 12, height = 6
        properties = {
          title  = "Tuổi request cũ nhất (giây)"
          region = local.region
          period = 60
          metrics = [
            ["AWS/SageMaker", "ApproximateAgeOfOldestRequest", "EndpointName", var.endpoint_name, { stat = "Maximum" }]
          ]
          annotations = {
            horizontal = [{ label = "Cold start bình thường (~10 phút)", value = 600 }]
          }
        }
      },
      {
        type = "metric", x = 0, y = 8, width = 12, height = 6
        properties = {
          # LƯU Ý: 'InvocationsProcesssed' -- BA chữ s. Đúng theo tài liệu AWS.
          # 'Invocations' KHÔNG được publish cho async endpoint: widget sẽ rỗng.
          title  = "Throughput và lỗi"
          region = local.region
          period = 300
          metrics = [
            ["AWS/SageMaker", "InvocationsProcesssed", "EndpointName", var.endpoint_name, "VariantName", var.variant_name, { stat = "Sum" }],
            [".", "InvocationFailures", ".", ".", ".", ".", { stat = "Sum" }],
            [".", "Invocation4XXErrors", ".", ".", ".", ".", { stat = "Sum" }],
            [".", "Invocation5XXErrors", ".", ".", ".", ".", { stat = "Sum" }],
            [".", "NotificationFailures", ".", ".", ".", ".", { stat = "Sum" }],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 8, width = 12, height = 6
        properties = {
          # ModelLatency là MICROsecond, hai cái kia là MILLIsecond.
          # Tách trục, nếu không biểu đồ chỉ là một đường thẳng vô dụng.
          title  = "Latency"
          region = local.region
          period = 300
          metrics = [
            ["AWS/SageMaker", "ModelLatency", "EndpointName", var.endpoint_name, "VariantName", var.variant_name, { stat = "Average", label = "ModelLatency (µs)", yAxis = "left" }],
            [".", "TimeInBacklog", ".", ".", ".", ".", { stat = "Average", label = "TimeInBacklog (ms)", yAxis = "right" }],
            [".", "TotalProcessingTime", ".", ".", ".", ".", { stat = "Average", label = "TotalProcessingTime (ms)", yAxis = "right" }],
          ]
          yAxis = {
            left  = { label = "microseconds" }
            right = { label = "milliseconds" }
          }
        }
      },
      {
        type = "metric", x = 0, y = 14, width = 12, height = 6
        properties = {
          title  = "GPU instance đang chạy (= đang tính tiền)"
          region = local.region
          period = 300
          metrics = [
            ["/aws/sagemaker/Endpoints", "GPUUtilization", "EndpointName", var.endpoint_name, "VariantName", var.variant_name, { stat = "Average" }],
            [".", "GPUMemoryUtilization", ".", ".", ".", ".", { stat = "Average" }],
            [".", "MemoryUtilization", ".", ".", ".", ".", { stat = "Average" }],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 14, width = 12, height = 6
        properties = {
          title  = "Lambda"
          region = local.region
          period = 300
          metrics = flatten([
            for k, v in var.lambda_names : [
              ["AWS/Lambda", "Invocations", "FunctionName", v, { stat = "Sum", label = "${k} gọi" }],
              [".", "Errors", ".", v, { stat = "Sum", label = "${k} lỗi" }],
            ]
          ])
        }
      },
      {
        type = "log", x = 0, y = 20, width = 24, height = 6
        properties = {
          title  = "Lỗi gần đây trên toàn pipeline"
          region = local.region
          query  = <<-EOT
            SOURCE '/aws/lambda/${var.lambda_names["submit-job"]}'
            | SOURCE '/aws/lambda/${var.lambda_names["result-handler"]}'
            | SOURCE '/aws/sagemaker/Endpoints/${var.endpoint_name}'
            | fields @timestamp, @log, @message
            | filter @message like /(?i)(error|exception|failed|traceback)/
            | sort @timestamp desc
            | limit 50
          EOT
        }
      },
    ]
  })
}

output "dashboard_url" {
  value = "https://${local.region}.console.aws.amazon.com/cloudwatch/home?region=${local.region}#dashboards:name=${aws_cloudwatch_dashboard.main.dashboard_name}"
}
output "alarm_topic_arn" { value = aws_sns_topic.alarms.arn }
```

Nối vào `main.tf`:

```hcl
module "observability" {
  source        = "./modules/observability"
  project_name  = var.project_name
  environment   = var.environment
  endpoint_name = module.inference.endpoint_name
  dlq_name      = "${var.project_name}-${var.environment}-lambda-dlq"
  lambda_names = {
    "create-job"     = "${var.project_name}-${var.environment}-create-job"
    "submit-job"     = "${var.project_name}-${var.environment}-submit-job"
    "result-handler" = "${var.project_name}-${var.environment}-result-handler"
  }
  alarm_email        = var.alarm_email
  monthly_budget_usd = var.monthly_budget_usd
}
```

### 2.3. Truy vết một job — bằng chứng của S3-A6

Điều kiện tiên quyết đã được cài từ Sprint 2: **`InferenceId = job_id`**. Tài liệu AWS xác nhận platform log của endpoint có chứa inference ID trong từng dòng. Nghĩa là một chuỗi UUID duy nhất xuyên suốt cả bốn dịch vụ.

**File: `scripts/trace-job.sh`**

```bash
#!/usr/bin/env bash
# Truy vết một job qua toàn bộ pipeline bằng đúng một ID.
# Đây chính là bằng chứng cho S3-A6.
set -euo pipefail

JOB_ID="${1:?dùng: trace-job.sh <job-id>}"
PREFIX="${FINCHART_PREFIX:-finchart-vlm-dev}"
ENDPOINT="${FINCHART_ENDPOINT:-${PREFIX}-vlm-async}"
SINCE="${2:-3h}"

echo "════════════════════════════════════════════════════════"
echo " TRACE: ${JOB_ID}"
echo "════════════════════════════════════════════════════════"

echo -e "\n── 1. create-job (nhận request) ──"
aws logs filter-log-events --log-group-name "/aws/lambda/${PREFIX}-create-job" \
  --filter-pattern "\"${JOB_ID}\"" --start-time "$(( ($(date +%s) - 10800) * 1000 ))" \
  --query 'events[].message' --output text || echo "  (không có)"

echo -e "\n── 2. submit-job (gọi SageMaker) ──"
aws logs filter-log-events --log-group-name "/aws/lambda/${PREFIX}-submit-job" \
  --filter-pattern "\"${JOB_ID}\"" --start-time "$(( ($(date +%s) - 10800) * 1000 ))" \
  --query 'events[].message' --output text || echo "  (không có)"

echo -e "\n── 3. SageMaker platform log (hàng đợi + định tuyến) ──"
# Log platform chứa inference ID -- và inference ID CHÍNH LÀ job_id.
aws logs filter-log-events --log-group-name "/aws/sagemaker/Endpoints/${ENDPOINT}" \
  --filter-pattern "\"${JOB_ID}\"" --start-time "$(( ($(date +%s) - 10800) * 1000 ))" \
  --query 'events[].message' --output text || echo "  (không có)"

echo -e "\n── 4. Container log (vLLM inference) ──"
aws logs filter-log-events --log-group-name "/aws/sagemaker/Endpoints/${ENDPOINT}" \
  --filter-pattern "job_id=${JOB_ID}" --start-time "$(( ($(date +%s) - 10800) * 1000 ))" \
  --query 'events[].message' --output text || echo "  (không có)"

echo -e "\n── 5. result-handler (callback) ──"
aws logs filter-log-events --log-group-name "/aws/lambda/${PREFIX}-result-handler" \
  --filter-pattern "\"${JOB_ID}\"" --start-time "$(( ($(date +%s) - 10800) * 1000 ))" \
  --query 'events[].message' --output text || echo "  (không có)"

echo -e "\n── 6. Trạng thái cuối trong Supabase ──"
curl -s "${SUPABASE_URL}/rest/v1/jobs?id=eq.${JOB_ID}&select=status,parsed_answer,error_code,error_message,timings_ms,submitted_at,completed_at" \
  -H "apikey: ${SUPABASE_SERVICE_KEY}" -H "Authorization: Bearer ${SUPABASE_SERVICE_KEY}" | jq

echo -e "\n── 7. Artifact trên S3 ──"
aws s3 ls "s3://${FINCHART_ARTIFACTS_BUCKET}/uploads/${JOB_ID}" || true
aws s3 ls "s3://${FINCHART_ARTIFACTS_BUCKET}/payloads/${JOB_ID}.json" || true
```

**Logs Insights — các truy vấn để lưu và chụp màn hình cho `observability.md`:**

```
# Q1. Vòng đời một job qua mọi dịch vụ, sắp theo thời gian
SOURCE '/aws/lambda/finchart-vlm-dev-create-job'
| SOURCE '/aws/lambda/finchart-vlm-dev-submit-job'
| SOURCE '/aws/lambda/finchart-vlm-dev-result-handler'
| SOURCE '/aws/sagemaker/Endpoints/finchart-vlm-dev-vlm-async'
| fields @timestamp, @log, @message
| filter @message like /<JOB_ID>/
| sort @timestamp asc
```

```
# Q2. Đếm notification trùng -- bằng chứng cho duplicate-inference rate = 0
fields @timestamp, job_id, event, duplicate
| filter event = "bỏ_qua_vì_trùng" or duplicate = 1
| stats count() as duplicate_deliveries by bin(1h)
```

```
# Q3. Phân bố lỗi theo error_code
fields @timestamp, job_id, error_code
| filter ispresent(error_code)
| stats count() as n by error_code
| sort n desc
```

```
# Q4. Latency inference của container (từ log có cấu trúc)
fields @timestamp, @message
| parse @message /xong trong (?<ms>\d+)ms/
| stats avg(ms) as avg_ms, pct(ms, 50) as p50, pct(ms, 95) as p95, max(ms) as max_ms
```

**Nghiệm thu T1 (S3-A6):** chạy `trace-job.sh` với một job thật, chụp lại output đầy đủ 7 bước, đưa vào `observability.md`. Đó chính là tiêu chí "truy vết được một job từ submit đến result".

---

## 3. T2 — Reaper: dọn job kẹt

Sprint 1 đã ghi nhận hai failure point này trong `architecture-v1.md`; giờ là lúc đóng chúng.

| Kẹt ở | Vì sao | Không xử lý thì |
|---|---|---|
| `pending` | Client xin presigned URL rồi không upload | Kẹt vĩnh viễn, `job_completion_rate` bị bóp méo |
| `submitted` | SNS không tới (thiếu `sns:Publish`, result-handler chết vào DLQ) | Kẹt vĩnh viễn, trông như đang chạy |

### 3.1. SQL

```bash
supabase migration new expire_stale_jobs
```

```sql
-- =====================================================================
-- Hai trạng thái này KHÔNG tự thoát ra được. Không có reaper, job kẹt mãi
-- và mọi thống kê hoàn tất đều sai.
-- =====================================================================

create or replace function public.expire_stale_jobs(
    p_pending_timeout_minutes   integer default 30,
    p_submitted_timeout_minutes integer default 45
)
returns table (job_id uuid, previous_status job_status, reason text)
language plpgsql
security definer
set search_path = public
as $$
begin
    return query
    with expired as (
        update public.jobs j
        set status        = 'failed',
            error_code    = case
                                when j.status = 'pending'   then 'UPLOAD_EXPIRED'
                                else 'CALLBACK_ERROR'
                            end,
            error_message = case
                                when j.status = 'pending'
                                    then format('Không nhận được ảnh trong %s phút', p_pending_timeout_minutes)
                                else format('Không có callback từ SageMaker trong %s phút', p_submitted_timeout_minutes)
                            end,
            completed_at  = now()
        where (
            (j.status = 'pending'
             and j.created_at < now() - make_interval(mins => p_pending_timeout_minutes))
            or
            -- submitted_timeout phải LỚN HƠN InvocationTimeoutSeconds (900s = 15 phút)
            -- CỘNG cold start (~10 phút). 45 phút cho biên an toàn: ta không muốn
            -- giết oan một job đang chờ endpoint thức dậy một cách hoàn toàn bình thường.
            (j.status = 'submitted'
             and j.submitted_at < now() - make_interval(mins => p_submitted_timeout_minutes))
        )
        returning j.id, j.status, j.error_code
    )
    select e.id, 'pending'::job_status, e.error_code from expired e;
end;
$$;

revoke all on function public.expire_stale_jobs from public, anon, authenticated;
grant execute on function public.expire_stale_jobs to service_role;
```

> **`p_submitted_timeout_minutes = 45` là con số phải tính, không được đoán.** Nó bắt buộc lớn hơn `InvocationTimeoutSeconds` (15 phút) cộng cold start tối đa (~10 phút) cộng biên. Đặt 20 phút, reaper sẽ giết oan mọi job gặp cold start — và bạn sẽ có một "bug" ma ám chỉ xuất hiện vào request đầu tiên sau khi endpoint ngủ.

### 3.2. Lambda

**File: `lambdas/reaper/handler.py`**

```python
"""Kích hoạt theo lịch bởi EventBridge. Ép job kẹt về trạng thái cuối.

Nếu không có nó, hai trạng thái kẹt đã biết sẽ tồn tại mãi, và mọi
job_completion_rate trong báo cáo đều là số dối.
"""
from __future__ import annotations

import json
import logging
import os

from supabase_client import rpc

log = logging.getLogger()
log.setLevel(logging.INFO)

PENDING_TIMEOUT   = int(os.environ.get("PENDING_TIMEOUT_MINUTES", "30"))
SUBMITTED_TIMEOUT = int(os.environ.get("SUBMITTED_TIMEOUT_MINUTES", "45"))


def handler(event, context):
    rows = rpc("expire_stale_jobs", {
        "p_pending_timeout_minutes": PENDING_TIMEOUT,
        "p_submitted_timeout_minutes": SUBMITTED_TIMEOUT,
    }) or []

    for r in rows:
        log.warning(json.dumps({
            "event": "job_hết_hạn",
            "job_id": r["job_id"],
            "previous_status": r["previous_status"],
            "reason": r["reason"],
        }))

    log.info(json.dumps({"event": "reaper_xong", "expired_count": len(rows)}))
    return {"expired": len(rows)}
```

Thêm vào `local.lambdas` trong module orchestration:

```hcl
"reaper" = {
  timeout = 60, memory = 256
  env = {
    PENDING_TIMEOUT_MINUTES   = "30"
    SUBMITTED_TIMEOUT_MINUTES = "45"
  }
}
```

Và lịch chạy:

```hcl
resource "aws_cloudwatch_event_rule" "reaper" {
  name                = "${local.prefix}-reaper"
  description         = "Ép job kẹt về trạng thái cuối"
  schedule_expression = "rate(10 minutes)"
}

resource "aws_cloudwatch_event_target" "reaper" {
  rule = aws_cloudwatch_event_rule.reaper.name
  arn  = aws_lambda_function.fn["reaper"].arn
}

resource "aws_lambda_permission" "reaper_events" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["reaper"].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.reaper.arn
}
```

Cập nhật `scripts/build-lambdas.sh`: thêm `reaper` vào vòng lặp.

---

## 4. T3 — Functional benchmark (S3-A3)

Chạy **đúng eval subset của Sprint 1** qua cloud pipeline. Câu hỏi cần trả lời không phải "model giỏi không" — Sprint 1 đã trả lời rồi. Câu hỏi là: **cloud pipeline có cho ra cùng kết quả với baseline không?**

**File: `scripts/run-cloud-benchmark.py`**

```python
#!/usr/bin/env python3
"""Chạy eval subset của Sprint 1 qua cloud pipeline, so với baseline.

Chỉ số quan trọng nhất KHÔNG phải accuracy, mà là AGREEMENT RATE giữa
cloud và baseline. Cùng model + cùng prompt + cùng seed thì phải ra cùng
đáp án. Lệch nghĩa là có thứ gì đó đã trôi giữa notebook và container --
và đó là bug hạ tầng, không phải bug model.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
from datasets import load_dataset

sys.path.insert(0, str(Path(__file__).parent.parent))
from finchart.metrics import is_correct, score

API_URL       = os.environ["FINCHART_API_URL"].rstrip("/")
SUPABASE_URL  = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_ANON = os.environ["SUPABASE_ANON_KEY"]

DATA_DIR = Path(__file__).parent.parent / "data"


def login() -> str:
    r = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": SUPABASE_ANON},
        json={"email": os.environ["TEST_USER_EMAIL"],
              "password": os.environ["TEST_USER_PASSWORD"]},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def submit(token: str, image: bytes, sha: str, sample: dict) -> dict:
    r = requests.post(
        f"{API_URL}/jobs",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "question": sample["question"],
            "question_type": sample["question_type"],
            "choices": sample.get("choices"),
            "image_sha256": sha,
            "image_content_type": "image/png",
            "image_bytes": len(image),
        },
        timeout=30,
    )
    r.raise_for_status()
    body = r.json()
    if body["upload_url"]:
        up = requests.put(body["upload_url"], data=image,
                          headers={"Content-Type": "image/png"}, timeout=120)
        up.raise_for_status()
    return body


def fetch_jobs(token: str, job_ids: list[str]) -> dict[str, dict]:
    """Lấy theo lô 50 để không dựng một URL dài vô tận."""
    out = {}
    for i in range(0, len(job_ids), 50):
        chunk = job_ids[i:i + 50]
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/jobs",
            params={"id": f"in.({','.join(chunk)})", "select": "*"},
            headers={"apikey": SUPABASE_ANON, "Authorization": f"Bearer {token}"},
            timeout=30,
        )
        r.raise_for_status()
        for job in r.json():
            out[job["id"]] = job
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="Giới hạn số sample (để thử nhanh)")
    ap.add_argument("--concurrency", type=int, default=4, help="Số submit song song")
    ap.add_argument("--poll-timeout", type=int, default=7200)
    args = ap.parse_args()

    subset = json.loads((DATA_DIR / "eval-subset.json").read_text())
    baseline = {
        json.loads(l)["sample_id"]: json.loads(l)
        for l in (DATA_DIR / "predictions-baseline.jsonl").read_text().splitlines() if l.strip()
    }

    wanted = set(subset["sample_ids"])
    if args.limit:
        wanted = set(sorted(wanted)[:args.limit])

    token = login()
    ds = load_dataset(subset["dataset_id"])[subset["split"]]

    COLUMN_MAP = {"question": "question", "image": "image", "answer": "answer", "type": "type"}
    TYPE_MAP = {}      # <-- copy từ notebooks/01
    assert TYPE_MAP, "Điền TYPE_MAP từ notebook EDA"

    # ---- Submit ----
    print(f"Đang gửi {len(wanted)} sample...")
    t_start = time.time()
    submissions = {}

    def work(idx_row):
        idx, row = idx_row
        sample_id = f"{subset['split']}-{idx}"
        img = row[COLUMN_MAP["image"]].convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        sha = hashlib.sha256(data).hexdigest()
        sample = {
            "question": row[COLUMN_MAP["question"]],
            "question_type": TYPE_MAP[row[COLUMN_MAP["type"]]],
            "choices": row.get("choices"),
        }
        body = submit(token, data, sha, sample)
        return sample_id, body, sample, str(row[COLUMN_MAP["answer"]])

    todo = [(i, r) for i, r in enumerate(ds) if f"{subset['split']}-{i}" in wanted]
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for sample_id, body, sample, truth in ex.map(work, todo):
            submissions[body["job_id"]] = {
                "sample_id": sample_id, "ground_truth": truth,
                "duplicate": body["duplicate"], **sample,
            }
            print(f"  {sample_id} -> {body['job_id'][:8]} "
                  f"{'(trùng)' if body['duplicate'] else ''}")

    submit_seconds = time.time() - t_start
    print(f"Gửi xong {len(submissions)} job trong {submit_seconds:.0f}s")
    # API trả job_id NGAY dù GPU chưa chạy gì. Đây chính là bằng chứng
    # "hệ thống không khóa luồng API" mà proposal mục 10.2 yêu cầu.

    # ---- Chờ ----
    print("\nĐang chờ hoàn tất (job đầu tiên gánh cold start ~10 phút)...")
    deadline = time.time() + args.poll_timeout
    job_ids = list(submissions)
    while time.time() < deadline:
        jobs = fetch_jobs(token, job_ids)
        done = sum(1 for j in jobs.values() if j["status"] in ("completed", "failed"))
        print(f"  {done}/{len(job_ids)} xong "
              f"({time.strftime('%H:%M:%S')})", flush=True)
        if done == len(job_ids):
            break
        time.sleep(30)

    jobs = fetch_jobs(token, job_ids)

    # ---- Chấm điểm ----
    records, agree, compared = [], 0, 0
    for job_id, meta in submissions.items():
        job = jobs.get(job_id, {})
        parsed = job.get("parsed_answer")
        qt = meta["question_type"]

        rec = {
            "sample_id": meta["sample_id"],
            "job_id": job_id,
            "question_type": qt,
            "ground_truth": meta["ground_truth"],
            "status": job.get("status"),
            "raw_output": job.get("raw_output"),
            "parsed_answer": parsed,
            "parse_status": job.get("parse_status") or "unparseable",
            "error_code": job.get("error_code"),
            "correct": bool(parsed) and is_correct(parsed, meta["ground_truth"], qt),
            "timings_ms": job.get("timings_ms"),
        }

        # ĐÂY LÀ CHỈ SỐ QUAN TRỌNG NHẤT CỦA CẢ SCRIPT.
        base = baseline.get(meta["sample_id"])
        if base and base.get("status") == "completed" and job.get("status") == "completed":
            compared += 1
            match = base["parsed_answer"] == parsed
            rec["baseline_answer"] = base["parsed_answer"]
            rec["agrees_with_baseline"] = match
            if match:
                agree += 1

        records.append(rec)

    out_path = DATA_DIR / "predictions-cloud.jsonl"
    with out_path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    completed = [r for r in records if r["status"] == "completed"]
    report = score(completed)
    report.update({
        "run_at": datetime.now(timezone.utc).isoformat(),
        "n_submitted": len(records),
        "n_completed": len(completed),
        "job_completion_rate": len(completed) / len(records) if records else 0,
        "submit_wall_seconds": round(submit_seconds, 1),
        "baseline_agreement": {
            "compared": compared,
            "agreed": agree,
            "rate": agree / compared if compared else None,
        },
        "errors_by_code": {},
    })
    for r in records:
        if r["error_code"]:
            report["errors_by_code"][r["error_code"]] = report["errors_by_code"].get(r["error_code"], 0) + 1

    (DATA_DIR / "cloud-benchmark-report.json").write_text(json.dumps(report, indent=2))
    print("\n" + json.dumps(report, indent=2))

    rate = report["baseline_agreement"]["rate"]
    if rate is not None and rate < 0.95:
        print(f"\n⚠  AGREEMENT {rate:.1%} < 95% — cloud và baseline lệch nhau.")
        print("   Đây là bug HẠ TẦNG, không phải model. Nghi ngờ theo thứ tự:")
        print("   1. Container và notebook dùng khác prompt_version/model_version")
        print("   2. max_pixels trong container khác trong config.py")
        print("   3. Ảnh bị re-encode làm đổi pixel (kiểm tra image_sha256)")
        print("   4. seed hoặc temperature không được truyền xuống")
        for r in records:
            if r.get("agrees_with_baseline") is False:
                print(f"   VD {r['sample_id']}: cloud={r['parsed_answer']!r} "
                      f"baseline={r['baseline_answer']!r}")
                break


if __name__ == "__main__":
    main()
```

```bash
eval "$(cd infrastructure && terraform output -raw smoke_test_env)"
python scripts/run-cloud-benchmark.py --limit 20     # thử trước
python scripts/run-cloud-benchmark.py                # chạy thật
```

**File: `docs/functional-benchmark.md`**

```markdown
# Functional Benchmark

**Chạy ngày:** <date> · **Subset:** <N> sample / <M> chart (seed 42, chốt từ Sprint 1)
**Model:** qwen2.5-vl-7b-instruct · **Prompt:** v1 · **Instance:** ml.g5.2xlarge

## 1. Ba điều cần xác nhận (proposal §10.6)

### 1.1. Chất lượng câu trả lời

| Nhóm | n | Accuracy cloud | Accuracy baseline (S1) | Chênh |
|---|---|---|---|---|
| Overall | | | | |
| true_false | | | | |
| multiple_choice | | | | |
| qa | | | | |

Parse success: <x>% · Strict parse: <y>% · QA tolerance: 5% (tương đối)

### 1.2. Job hoàn tất đúng trạng thái và lưu đúng artifact

| Chỉ số | Giá trị |
|---|---|
| Job completion rate | <x>% |
| Lỗi theo error_code | <bảng> |
| Job có đầy đủ trace | <x>/<N> |
| Job có input_s3_uri + output_s3_uri | <x>/<N> |

### 1.3. Hạ tầng tái lập được với chi phí đã ghi nhận

Xem `terraform-plan.txt` và `cloud-cost.md`.

## 2. Cloud có khớp baseline không — chỉ số then chốt

| | |
|---|---|
| Số sample so được | <n> |
| Khớp | <n> |
| **Agreement rate** | **<x>%** |

Cùng model, cùng prompt version, cùng seed, `temperature=0`.
Agreement < 100% cần được giải thích, không được bỏ qua.

### Các trường hợp lệch
<liệt kê, mỗi cái kèm giả thuyết nguyên nhân>

## 3. Đặc tính vận hành (ghi nhận, không tối ưu)

| Chỉ số | Giá trị |
|---|---|
| Thời gian gửi hết <N> job | <s> — API không chờ GPU |
| Cold start (job đầu) | <phút> |
| Model inference p50/p95 | <ms> / <ms> |
| End-to-end p50/p95 | <ms> / <ms> |
| Backlog đỉnh | <n> |
| Tổng wall-clock | <phút> |

## 4. Giới hạn

- Subset <N>/<tổng> sample, chọn theo chart_id với seed 42. Không phải toàn bộ benchmark.
- QA chấm bằng so số với tolerance 5%; đáp án dạng chữ chấm bằng so chuỗi không phân biệt hoa thường. Đây là quy ước của dự án, không phải chuẩn của FinChart-Bench.
- Concurrency = 1 mỗi instance (ADR-001). Số liệu throughput không phản ánh giới hạn của model.
- Chạy một lần. Với `temperature=0` thì đầu ra là tất định, nhưng chưa kiểm chứng bằng nhiều lần chạy.
```

---

## 5. T4 — Reliability test (S3-A4)

Bao trọn 8 kịch bản ở mục 11 proposal.

**File: `tests/reliability/test_failure_modes.py`**

```python
"""Mỗi test ép một kiểu lỗi và kiểm tra hệ thống về ĐÚNG trạng thái cuối
với ĐÚNG error_code. Đây là bằng chứng cho S3-A4.

Nguyên tắc: một job KHÔNG BAO GIỜ được kẹt. Nó phải completed hoặc failed,
và nếu failed thì phải nói được vì sao.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import time

import boto3
import pytest
import requests
from PIL import Image

from conftest import make_chart, poll_job


# ── Kịch bản 5: ảnh lỗi / quá lớn / định dạng không hỗ trợ ────────────

def test_oversized_image_rejected_at_api(api_url, user_token):
    """Chặn ở API, KHÔNG được để tới GPU. Ảnh xấu không đáng một cold start."""
    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "test?", "question_type": "qa", "image_sha256": "a" * 64,
              "image_content_type": "image/png", "image_bytes": 50_000_000},
        timeout=15,
    )
    assert r.status_code == 400
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_unsupported_format_rejected(api_url, user_token):
    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "test?", "question_type": "qa", "image_sha256": "a" * 64,
              "image_content_type": "application/pdf", "image_bytes": 1000},
        timeout=15,
    )
    assert r.status_code == 400


def test_content_length_mismatch_rejected_by_s3(api_url, user_token):
    """Presigned URL ghim ContentLength vào chữ ký. Khai 1000 byte rồi
    upload 5MB thì S3 phải từ chối -- đây là thứ khiến validation kích thước
    trở thành ràng buộc thật chứ không phải lời đề nghị."""
    image, sha = make_chart(seed=41)
    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "test?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": 1000},   # nói dối
        timeout=15,
    )
    assert r.status_code == 201
    up = requests.put(r.json()["upload_url"], data=image,
                      headers={"Content-Type": "image/png"}, timeout=30)
    assert up.status_code >= 400, "S3 đáng lẽ phải từ chối kích thước sai"


def test_corrupt_image_fails_cleanly(api_url, supabase, user_token):
    """Bytes rác qua được API (sha hợp lệ, size hợp lệ) nhưng container
    không mở được. Phải thành failed có error_code, KHÔNG được kẹt."""
    junk = b"\x89PNG\r\n\x1a\n" + os.urandom(2048)     # header PNG + rác
    sha = hashlib.sha256(junk).hexdigest()

    r = requests.post(
        f"{api_url}/jobs",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "What is shown?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(junk)},
        timeout=15,
    )
    assert r.status_code == 201
    job_id = r.json()["job_id"]
    requests.put(r.json()["upload_url"], data=junk,
                 headers={"Content-Type": "image/png"}, timeout=30)

    job = poll_job(supabase, user_token, job_id, timeout=2400)
    assert job["status"] == "failed"
    assert job["error_code"] in ("IMAGE_CORRUPT", "VALIDATION_ERROR", "INFERENCE_ERROR")
    assert job["error_message"], "job failed phải có thông tin lỗi"
    assert job["completed_at"], "trạng thái cuối phải có completed_at"


# ── Kịch bản 3: idempotency ───────────────────────────────────────────

def test_duplicate_request_no_second_inference(api_url, supabase, user_token):
    """Gửi cùng payload 5 lần -> 1 job, 1 inference."""
    image, sha = make_chart(seed=42)
    payload = {"question": "What is Q3?", "question_type": "qa", "image_sha256": sha,
               "image_content_type": "image/png", "image_bytes": len(image)}
    h = {"Authorization": f"Bearer {user_token}"}

    r1 = requests.post(f"{api_url}/jobs", headers=h, json=payload, timeout=15)
    assert r1.status_code == 201
    job_id = r1.json()["job_id"]
    requests.put(r1.json()["upload_url"], data=image,
                 headers={"Content-Type": "image/png"}, timeout=60)

    for i in range(4):
        r = requests.post(f"{api_url}/jobs", headers=h, json=payload, timeout=15)
        assert r.status_code == 200, f"lần {i+2} đáng lẽ 200 (trùng)"
        assert r.json()["duplicate"] is True
        assert r.json()["job_id"] == job_id
        assert r.json()["upload_url"] is None

    job = poll_job(supabase, user_token, job_id)
    assert job["status"] == "completed"
    assert job["retry_count"] == 0


def test_reupload_same_image_does_not_rerun(api_url, supabase, user_token):
    """Upload lại đúng key -> S3 event lại -> submit-job phải bỏ qua
    vì job không còn ở 'pending'."""
    image, sha = make_chart(seed=43)
    r = requests.post(
        f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "What is Q1?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(image)},
        timeout=15,
    )
    job_id = r.json()["job_id"]
    url = r.json()["upload_url"]

    requests.put(url, data=image, headers={"Content-Type": "image/png"}, timeout=60)
    job = poll_job(supabase, user_token, job_id)
    assert job["status"] == "completed"
    first_answer = job["parsed_answer"]
    first_completed = job["completed_at"]

    # Upload lại: presigned URL còn hạn, event bắn lại.
    requests.put(url, data=image, headers={"Content-Type": "image/png"}, timeout=60)
    time.sleep(60)

    job2 = poll_job(supabase, user_token, job_id, timeout=120)
    assert job2["parsed_answer"] == first_answer
    assert job2["completed_at"] == first_completed, "job đã completed không được chạy lại"


# ── Kịch bản 6: timeout ───────────────────────────────────────────────

@pytest.mark.slow
def test_inference_timeout(api_url, supabase, user_token):
    """Hạ InvocationTimeoutSeconds xuống 1s để ép timeout.

    CẦN THAO TÁC TAY: tạm đặt INVOCATION_TIMEOUT_SECONDS=1 trên
    submit-job Lambda, chạy test, rồi trả lại.

    aws lambda update-function-configuration \\
      --function-name finchart-vlm-dev-submit-job \\
      --environment 'Variables={INVOCATION_TIMEOUT_SECONDS=1,...}'
    """
    if os.environ.get("TIMEOUT_TEST_ARMED") != "1":
        pytest.skip("Đặt TIMEOUT_TEST_ARMED=1 sau khi đã chỉnh Lambda")

    image, sha = make_chart(seed=44)
    r = requests.post(
        f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "Phân tích chi tiết biểu đồ này.", "question_type": "qa",
              "image_sha256": sha, "image_content_type": "image/png",
              "image_bytes": len(image)},
        timeout=15,
    )
    job_id = r.json()["job_id"]
    requests.put(r.json()["upload_url"], data=image,
                 headers={"Content-Type": "image/png"}, timeout=60)

    job = poll_job(supabase, user_token, job_id, timeout=1800)
    assert job["status"] == "failed"
    assert job["error_code"] == "INFERENCE_TIMEOUT"
```

**File: `tests/reliability/test_callback_failure.py`**

```python
"""Kịch bản 4 + callback failure: dừng worker giữa chừng, phá callback.

Đây là thứ nặng tay nhất trong bộ test, nên tách file riêng.
"""
import json
import os
import time

import boto3
import pytest
import requests

from conftest import make_chart, poll_job

sm = boto3.client("sagemaker")
sns = boto3.client("sns")
lam = boto3.client("lambda")
sqs = boto3.client("sqs")

ENDPOINT = os.environ["FINCHART_ENDPOINT_NAME"]
PREFIX = os.environ.get("FINCHART_PREFIX", "finchart-vlm-dev")


@pytest.mark.slow
@pytest.mark.destructive
def test_duplicate_sns_notification_is_idempotent(supabase, user_token, api_url):
    """SNS giao at-least-once. Ta phát lại thủ công cùng một notification
    và kiểm tra kết quả KHÔNG bị đè.

    Đây là bằng chứng trực tiếp cho "duplicate-inference rate" ở proposal §10.5.
    """
    image, sha = make_chart(seed=51)
    r = requests.post(
        f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "What is Q2?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(image)},
        timeout=15,
    )
    job_id = r.json()["job_id"]
    requests.put(r.json()["upload_url"], data=image,
                 headers={"Content-Type": "image/png"}, timeout=60)

    job = poll_job(supabase, user_token, job_id)
    assert job["status"] == "completed"
    original_answer = job["parsed_answer"]
    original_completed_at = job["completed_at"]

    # Phát lại y hệt notification SageMaker đã gửi.
    fake = {
        "awsRegion": os.environ.get("AWS_REGION", "ap-southeast-1"),
        "invocationStatus": "Completed",
        "inferenceId": job_id,
        "requestParameters": {"endpointName": ENDPOINT, "inputLocation": job["input_s3_uri"]},
        "responseParameters": {"outputLocation": job["output_s3_uri"]},
        "eventSource": "aws:sagemaker",
        "eventName": "InferenceResult",
    }
    topic_arn = os.environ["FINCHART_SUCCESS_TOPIC_ARN"]
    sns.publish(TopicArn=topic_arn, Message=json.dumps(fake))
    time.sleep(45)

    job2 = poll_job(supabase, user_token, job_id, timeout=60)
    assert job2["parsed_answer"] == original_answer
    assert job2["completed_at"] == original_completed_at, \
        "Notification trùng đã ghi đè kết quả -- update có điều kiện bị hỏng"

    # Nặng đô hơn: phát lại một notification FAILED cho job đã completed.
    # Job phải giữ nguyên completed. Trigger DB là chốt chặn ở đây.
    sns.publish(TopicArn=os.environ["FINCHART_ERROR_TOPIC_ARN"], Message=json.dumps({
        **fake, "invocationStatus": "Failed", "failureReason": "notification giả trễ",
    }))
    time.sleep(45)

    job3 = poll_job(supabase, user_token, job_id, timeout=60)
    assert job3["status"] == "completed", \
        "Notification failed đến muộn đã lật ngược một job đã hoàn tất"


@pytest.mark.slow
@pytest.mark.destructive
def test_worker_restart_mid_job(supabase, user_token, api_url):
    """Kịch bản 4 của proposal: dừng worker giữa lúc đang xử lý, rồi khởi động lại.

    Với SageMaker Async, "dừng worker" = update endpoint (thay instance).
    Request đã nằm trong hàng đợi nội bộ nên PHẢI sống sót -- đó chính là
    lý do chọn kiến trúc async ngay từ đầu. Test này chứng minh điều đó.

    Mất ~30 phút. Chạy một lần, ghi log lại làm bằng chứng.
    """
    image, sha = make_chart(seed=52)
    r = requests.post(
        f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "What is Q4?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(image)},
        timeout=15,
    )
    job_id = r.json()["job_id"]
    requests.put(r.json()["upload_url"], data=image,
                 headers={"Content-Type": "image/png"}, timeout=60)

    # Chờ tới lúc SageMaker nhận job vào hàng đợi.
    time.sleep(30)

    cfg = sm.describe_endpoint(EndpointName=ENDPOINT)["EndpointConfigName"]
    print(f"Ép thay instance bằng update-endpoint (config {cfg})...")
    sm.update_endpoint(EndpointName=ENDPOINT, EndpointConfigName=cfg,
                       RetainAllVariantProperties=True)

    # Job phải vẫn hoàn tất -- hàng đợi nội bộ của SageMaker giữ nó lại.
    job = poll_job(supabase, user_token, job_id, timeout=3600)
    assert job["status"] == "completed", \
        f"Job không sống sót qua việc thay instance: {job.get('error_code')}"
    assert job["parsed_answer"] is not None


@pytest.mark.slow
@pytest.mark.destructive
def test_reaper_expires_abandoned_pending_job(api_url, supabase, user_token):
    """Xin URL rồi không upload -> reaper phải ép về failed.

    Cần hạ PENDING_TIMEOUT_MINUTES=1 trên reaper Lambda trước khi chạy.
    """
    if os.environ.get("REAPER_TEST_ARMED") != "1":
        pytest.skip("Đặt PENDING_TIMEOUT_MINUTES=1 trên reaper rồi REAPER_TEST_ARMED=1")

    image, sha = make_chart(seed=53)
    r = requests.post(
        f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
        json={"question": "bỏ rơi?", "question_type": "qa", "image_sha256": sha,
              "image_content_type": "image/png", "image_bytes": len(image)},
        timeout=15,
    )
    job_id = r.json()["job_id"]
    # CỐ TÌNH không upload.

    lam.invoke(FunctionName=f"{PREFIX}-reaper", InvocationType="RequestResponse")
    time.sleep(90)
    lam.invoke(FunctionName=f"{PREFIX}-reaper", InvocationType="RequestResponse")

    job = poll_job(supabase, user_token, job_id, timeout=180)
    assert job["status"] == "failed"
    assert job["error_code"] == "UPLOAD_EXPIRED"


def test_dlq_is_empty(dlq_url):
    """Không phải kịch bản lỗi, mà là chốt chặn: DLQ có tin = có kết quả
    bốc hơi ở đâu đó. Chạy sau MỌI test khác."""
    attrs = sqs.get_queue_attributes(
        QueueUrl=dlq_url, AttributeNames=["ApproximateNumberOfMessages"]
    )["Attributes"]
    n = int(attrs["ApproximateNumberOfMessages"])
    if n:
        msgs = sqs.receive_message(QueueUrl=dlq_url, MaxNumberOfMessages=5)
        print(json.dumps(msgs.get("Messages", []), indent=2))
    assert n == 0, f"DLQ có {n} message -- có job mất kết quả"
```

**File: `docs/reliability-test.md`**

```markdown
# Reliability Test Report

**Chạy ngày:** <date> · **Commit:** <sha>

## Ma trận kịch bản (proposal §11)

| # | Kịch bản | Cách ép lỗi | Trạng thái cuối kỳ vọng | Thực tế | error_code | Trace | ✓ |
|---|---|---|---|---|---|---|---|
| 1 | Request hợp lệ | happy path | completed | | — | | ☐ |
| 2 | Nhiều request đồng thời | 20 job song song | tất cả completed | | — | | ☐ |
| 3 | Gửi lại cùng idempotency key | POST 5 lần | 1 job, 1 inference | | — | | ☐ |
| 4 | Dừng worker giữa chừng | `update-endpoint` | completed (sống sót) | | — | | ☐ |
| 5a | Ảnh quá lớn | image_bytes=50MB | từ chối ở API | | VALIDATION_ERROR | | ☐ |
| 5b | Định dạng không hỗ trợ | content_type=pdf | từ chối ở API | | VALIDATION_ERROR | | ☐ |
| 5c | Ảnh hỏng | bytes rác | failed | | IMAGE_CORRUPT | | ☐ |
| 5d | Sai kích thước khai báo | khai 1KB, gửi 5MB | S3 từ chối | | — | | ☐ |
| 6 | Inference timeout | InvocationTimeout=1s | failed | | INFERENCE_TIMEOUT | | ☐ |
| 7 | Chạy lại subset sau redeploy | destroy + apply | cùng kết quả | | — | | ☐ |
| 8 | Cache cùng ảnh cùng câu hỏi | duplicate | trả job cũ | | — | | ☐ |
| 9 | SNS gửi trùng | publish tay 2 lần | không đè kết quả | | — | | ☐ |
| 10 | SNS failed đến muộn | publish tay | giữ nguyên completed | | — | | ☐ |
| 11 | Job pending bị bỏ rơi | không upload | failed sau timeout | | UPLOAD_EXPIRED | | ☐ |

## Chỉ số (proposal §10.5)

| Chỉ số | Giá trị | Nguồn |
|---|---|---|
| Request failure rate | | cloud-benchmark-report.json |
| Retry success rate | | Lambda retry metrics |
| Job ghi đúng sau inference/callback failure | | ma trận trên |
| **Duplicate-inference rate** | | Logs Insights Q2 |
| Cache-hit rate (= idempotency hit) | | tỷ lệ `duplicate: true` từ create-job |
| DLQ depth sau toàn bộ test | 0 | SQS |

## Bằng chứng
- Trace đầy đủ cho mỗi kịch bản: <link/paste>
- CloudWatch log: <đường dẫn>
- Job record: <paste JSON>

## Những gì học được
<Cái gì hỏng theo cách bạn không ngờ tới. Phần này là phần có giá trị nhất
của báo cáo — đừng bỏ trống.>
```

---

## 6. T5 — Concurrency test

Proposal chỉ yêu cầu "một concurrency test nhỏ để chứng minh hệ thống không khóa luồng API". Không cần Locust cho việc đó.

**File: `tests/reliability/test_concurrency.py`**

```python
"""Kịch bản 2: nhiều request đồng thời, quan sát async backlog.

Điều cần chứng minh KHÔNG phải throughput. Mà là: API trả job_id ngay lập tức
trong khi GPU vẫn đang xử lý cái đầu tiên. Đó là toàn bộ lý do tồn tại của
kiến trúc bất đồng bộ.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import boto3
import requests

from conftest import make_chart, poll_job

cw = boto3.client("cloudwatch")
N_JOBS = 20


def test_concurrent_submissions_do_not_block_api(api_url, supabase, user_token):
    def submit(seed: int) -> tuple[str, float]:
        image, sha = make_chart(seed=1000 + seed)
        t0 = time.perf_counter()
        r = requests.post(
            f"{api_url}/jobs", headers={"Authorization": f"Bearer {user_token}"},
            json={"question": f"What is Q{seed % 4 + 1}?", "question_type": "qa",
                  "image_sha256": sha, "image_content_type": "image/png",
                  "image_bytes": len(image)},
            timeout=30,
        )
        r.raise_for_status()
        body = r.json()
        requests.put(body["upload_url"], data=image,
                     headers={"Content-Type": "image/png"}, timeout=60)
        return body["job_id"], time.perf_counter() - t0

    t_start = time.time()
    with ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(submit, range(N_JOBS)))
    submit_wall = time.time() - t_start

    job_ids = [j for j, _ in results]
    latencies = sorted(t for _, t in results)

    print(f"\nGửi {N_JOBS} job trong {submit_wall:.1f}s")
    print(f"Latency API: p50={latencies[len(latencies)//2]:.2f}s "
          f"max={latencies[-1]:.2f}s")

    # ĐÂY LÀ ASSERT QUAN TRỌNG NHẤT CỦA CẢ FILE.
    # Inference mất 5-20 GIÂY mỗi cái. Nếu API đồng bộ, 20 job sẽ mất
    # vài phút. Ở đây phải xong trong vài giây -- vì API không hề chờ GPU.
    assert submit_wall < 60, (
        f"Gửi {N_JOBS} job mất {submit_wall:.0f}s. API đang bị chặn bởi GPU."
    )
    assert latencies[-1] < 10, f"Có request mất {latencies[-1]:.1f}s -- API đang chờ cái gì đó"

    # Backlog phải phình lên. Nếu không, request chưa hề tới hàng đợi.
    time.sleep(120)
    metrics = cw.get_metric_statistics(
        Namespace="AWS/SageMaker",
        MetricName="ApproximateBacklogSize",
        Dimensions=[{"Name": "EndpointName", "Value": os.environ["FINCHART_ENDPOINT_NAME"]}],
        StartTime=datetime.now(timezone.utc) - timedelta(minutes=10),
        EndTime=datetime.now(timezone.utc),
        Period=60,
        Statistics=["Maximum"],
    )
    peak = max((d["Maximum"] for d in metrics["Datapoints"]), default=0)
    print(f"Backlog đỉnh: {peak}")
    assert peak > 1, "Backlog không phình -- request có thực sự vào hàng đợi không?"

    # Rồi tất cả phải hoàn tất. Không được rơi cái nào.
    completed = 0
    for job_id in job_ids:
        job = poll_job(supabase, user_token, job_id, timeout=3600)
        if job["status"] == "completed":
            completed += 1
        else:
            print(f"  {job_id[:8]} FAILED: {job.get('error_code')}")

    print(f"Hoàn tất: {completed}/{N_JOBS}")
    assert completed >= N_JOBS * 0.95, f"Chỉ {completed}/{N_JOBS} hoàn tất"
```

> **Chụp màn hình biểu đồ backlog trong lúc test này chạy.** Đó là hình ảnh trực quan nhất cho báo cáo cuối: đường backlog vọt lên 20 rồi tụt dần về 0, trong khi API latency phẳng lì. Một cái ảnh nói thay cả trang chữ.

---

## 7. T6 — Cost (S3-A5)

### 7.1. Lấy số thật

```bash
# Chi phí thực tế theo tag, chia theo service
aws ce get-cost-and-usage \
  --time-period Start=$(date -d '30 days ago' +%Y-%m-%d),End=$(date +%Y-%m-%d) \
  --granularity DAILY --metrics UnblendedCost \
  --filter '{"Tags":{"Key":"CostCenter","Values":["finchart-vlm"]}}' \
  --group-by Type=DIMENSION,Key=SERVICE \
  --output json > docs/evidence/cost-by-service.json

# Số giờ GPU thực sự chạy -- đây là con số quyết định hóa đơn
aws cloudwatch get-metric-statistics \
  --namespace /aws/sagemaker/Endpoints --metric-name GPUUtilization \
  --dimensions Name=EndpointName,Value=$(cd infrastructure && terraform output -raw endpoint_name) \
               Name=VariantName,Value=AllTraffic \
  --start-time $(date -d '7 days ago' -Iseconds) --end-time $(date -Iseconds) \
  --period 300 --statistics Average \
  --query 'length(Datapoints)' --output text
# Nhân với 5 phút = số phút endpoint thực sự sống.
```

> **`length(Datapoints)` × 5 phút** là cách đo giờ GPU đơn giản nhất và đủ chính xác: metric chỉ được phát khi có instance chạy. Không có datapoint = không có instance = không tính tiền. Đó cũng chính là bằng chứng scale-to-zero hoạt động.

**File: `docs/cloud-cost.md`**

```markdown
# Cloud Cost Report

**Kỳ:** <ngày> đến <ngày> · **Region:** ap-southeast-1

> Mọi đơn giá dưới đây phải được kiểm chứng lại tại AWS Pricing Calculator
> vào ngày lập báo cáo. Giá thay đổi theo region và theo thời gian.

## 1. Resource inventory

Sinh bằng `terraform state list`. Phải khớp `architecture-final.md`.

| Loại | Tên | Có tính tiền khi rảnh? |
|---|---|---|
| SageMaker Async Endpoint | <name> | **Không — scale to zero** |
| SageMaker Model | <name> | Không |
| Endpoint Configuration | <name> | Không |
| S3 (artifacts) | <bucket> | Có — theo GB tháng |
| S3 (models) | <bucket> | Có — ~16GB cố định |
| ECR | <repo> | Có — ~10GB/image, giữ 3 image |
| Lambda × 4 | | Gần như không (free tier) |
| SNS × 3 | | Gần như không |
| SQS DLQ | | Gần như không |
| Secrets Manager | 1 secret | Có — cố định theo tháng |
| CloudWatch Logs | 5 log group | Có — theo GB nạp vào |

## 2. Chi phí GPU — hạng mục thống trị

| | |
|---|---|
| Instance | ml.g5.2xlarge |
| Đơn giá on-demand | $<X>/giờ ← **kiểm chứng lại** |
| Giờ GPU đã dùng trong kỳ | <H> |
| **Chi phí GPU** | **$<X × H>** |
| Chi phí idle | **$0** — MinCapacity = 0 |

### Scale-to-zero tiết kiệm được bao nhiêu

| Kịch bản | Giờ/tháng | Chi phí |
|---|---|---|
| Real-time endpoint (chạy 24/7) | 730 | $<X × 730> |
| Async + scale-to-zero (thực tế) | <H> | $<X × H> |
| **Tiết kiệm** | | **$<chênh> (<%>)** |

Đây chính là hệ quả định lượng của ADR-001. Real-time endpoint bị loại vì
giới hạn 60s ở `/invocations`; scale-to-zero là phần thưởng kèm theo, và
nó là thứ giữ dự án nằm trong ngân sách.

Cái giá phải trả: cold start 8–12 phút cho request đầu tiên sau khi ngủ.
Với đề tài này, đó là món hời.

## 3. Chi phí mỗi request

| | |
|---|---|
| Job đã chạy trong kỳ | <N> |
| Tổng chi phí | $<T> |
| **Trung bình / request** | **$<T/N>** |
| **Trên 100 request** | **$<T/N × 100>** |

Cảnh báo diễn giải: cold start được phân bổ đều cho mọi request trong con số
này. Chạy benchmark 300 sample liền mạch thì cold start chỉ chịu một lần, nên
chi phí biên mỗi request thấp hơn nhiều so với chạy lẻ tẻ mỗi lần một job.

| Kiểu dùng | ~$/request |
|---|---|
| Benchmark 300 sample liền mạch | $<...> |
| Một job lẻ (endpoint đang ngủ) | $<...> ← cold start nuốt trọn |

## 4. Chi phí khác

| Service | Chi phí | Ghi chú |
|---|---|---|
| S3 | $ | Lifecycle: artifacts 30 ngày, uploads 7 ngày |
| ECR | $ | Giữ 3 image gần nhất |
| Lambda | $ | |
| CloudWatch | $ | Log giữ 14 ngày |
| Secrets Manager | $ | |
| Data transfer | $ | |

## 5. Kiểm soát chi phí đang áp dụng

- [x] Scale-to-zero (MinCapacity = 0)
- [x] Budget alert 50% / 80% / 100% forecasted
- [x] S3 lifecycle policy
- [x] ECR lifecycle policy (giữ 3)
- [x] CloudWatch log retention 14 ngày
- [x] `terraform destroy -target=module.inference` để thu hồi GPU riêng
- [x] Tag CostCenter trên mọi resource
- [x] max_instance_count = 1

## 6. Chiến lược teardown

```bash
# Hàng ngày sau khi làm xong: thu hồi GPU, giữ dữ liệu
terraform destroy -target=module.inference     # -> $0/giờ GPU

# Sau khi nghiệm thu: xóa hết trừ model
terraform destroy
```

Xem `terraform-destroy-plan.txt` (S3-A2) để biết chính xác cái gì bị xóa,
cái gì được giữ.
```

---

## 8. T7 — Terraform workflow (S3-A1, S3-A2)

### 8.1. Bằng chứng

```bash
cd infrastructure

terraform fmt -check -recursive
terraform validate

terraform plan -var="image_tag=$(git rev-parse --short HEAD)" -out=tfplan
terraform show -no-color tfplan > ../docs/terraform-plan.txt          # S3-A1

terraform state list > ../docs/evidence/resource-inventory.txt
terraform output -json > ../docs/evidence/outputs.json

# S3-A2: destroy plan. Sinh ra, ĐỌC KỸ, KHÔNG apply.
terraform plan -destroy -out=destroy.tfplan
terraform show -no-color destroy.tfplan > ../docs/terraform-destroy-plan.txt
rm destroy.tfplan
```

**Đọc `terraform-destroy-plan.txt` bằng mắt.** Xác nhận:

| Kỳ vọng | Vì sao |
|---|---|
| Endpoint, endpoint config, model: **destroy** | GPU phải thu hồi được, đây là điểm cốt lõi của S3-A2 |
| Bucket artifacts: **destroy** | `force_destroy = true`, dev thì được |
| Bucket models: **KHÔNG destroy** | `force_destroy = false` — chứa 16GB mất 40 phút upload lại |
| Secrets Manager: **destroy** | `recovery_window_in_days = 0` |
| Log group: **destroy** | |
| Bucket tfstate: **không có trong plan** | Nó thuộc bootstrap, state riêng. Đúng như thiết kế. |

Nếu bucket models xuất hiện trong danh sách destroy → `force_destroy` đang bật, sửa ngay.

### 8.2. Chu trình apply/update/destroy (M3.2)

Chứng minh cả ba, không chỉ apply.

```bash
# ---- UPDATE: sửa code, đổi tag, endpoint update tại chỗ ----
# Sửa một dòng log trong inference/serve.py
./scripts/build-image.sh <repo> $(git rev-parse --short HEAD)
terraform plan -var="image_tag=$(git rev-parse --short HEAD)"
# Kỳ vọng: model + endpoint_configuration được TẠO MỚI (create_before_destroy),
# endpoint UPDATE tại chỗ. Không có thời gian chết.
terraform apply -var="image_tag=$(git rev-parse --short HEAD)"

# ---- DESTROY rồi APPLY lại: bằng chứng tái lập được (kịch bản 7) ----
terraform destroy -target=module.inference
python scripts/run-cloud-benchmark.py --limit 5      # phải fail: không có endpoint
terraform apply -var="image_tag=$(git rev-parse --short HEAD)"
python scripts/run-cloud-benchmark.py --limit 5      # phải cho CÙNG kết quả
```

Ghi lại kết quả lần chạy trước và sau redeploy vào `functional-benchmark.md`. Chúng phải khớp — đó là kịch bản 7 của proposal.

### 8.3. CI

**File: `.github/workflows/terraform.yml`**

```yaml
name: Terraform

on:
  pull_request:
    paths: ['infrastructure/**', 'lambdas/**', 'finchart/**']
  push:
    branches: [main]

permissions:
  contents: read
  id-token: write        # OIDC, không dùng access key tĩnh
  pull-requests: write

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with: { python-version: '3.12' }

      - name: Unit test (prompt/parser/contract)
        run: |
          pip install pytest
          pytest tests/unit -v

      - name: Build lambda artifacts
        # PHẢI chạy trước terraform: archive_file trỏ vào build/,
        # thiếu nó thì plan sẽ fail với lỗi khó hiểu về source_dir.
        run: |
          chmod +x scripts/*.sh
          ./scripts/build-lambda-layer.sh
          ./scripts/build-lambdas.sh

      - uses: hashicorp/setup-terraform@v3
        with: { terraform_version: '1.9.8' }

      - name: Format
        run: terraform -chdir=infrastructure fmt -check -recursive

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ap-southeast-1

      - name: Init
        run: terraform -chdir=infrastructure init

      - name: Validate
        run: terraform -chdir=infrastructure validate

      - name: Plan
        id: plan
        env:
          TF_VAR_supabase_url: ${{ secrets.SUPABASE_URL }}
          TF_VAR_supabase_service_role_key: ${{ secrets.SUPABASE_SERVICE_ROLE_KEY }}
          TF_VAR_supabase_anon_key: ${{ secrets.SUPABASE_ANON_KEY }}
        run: |
          terraform -chdir=infrastructure plan \
            -var="image_tag=${GITHUB_SHA::7}" -no-color -out=tfplan 2>&1 | tee plan.txt
          echo "exitcode=$?" >> $GITHUB_OUTPUT

      - name: Comment plan lên PR
        uses: actions/github-script@v7
        if: github.event_name == 'pull_request'
        with:
          script: |
            const fs = require('fs');
            let plan = fs.readFileSync('plan.txt', 'utf8');
            if (plan.length > 60000) plan = plan.slice(0, 60000) + '\n... (cắt bớt)';
            github.rest.issues.createComment({
              issue_number: context.issue.number,
              owner: context.repo.owner,
              repo: context.repo.repo,
              body: `#### Terraform Plan\n\`\`\`\n${plan}\n\`\`\``
            });
```

> CI chỉ `plan`, không `apply`. Apply một endpoint GPU cần một người nhìn plan và bấm nút. Đây là ranh giới có chủ ý — proposal §14 xếp "Terraform thay đổi tài nguyên ngoài ý muốn" là một rủi ro cần kiểm soát.

---

## 9. T8 — Demo (S3-A9)

**File: `demo/app.py`**

```python
"""Demo Gradio. Đi qua ĐÚNG API công khai — không có đường tắt.

Nếu demo bỏ qua API và gọi thẳng SageMaker, nó không chứng minh được gì
về hệ thống bạn đã xây.
"""
from __future__ import annotations

import hashlib
import io
import os
import time

import gradio as gr
import requests
from PIL import Image

API_URL       = os.environ["FINCHART_API_URL"].rstrip("/")
SUPABASE_URL  = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_ANON = os.environ["SUPABASE_ANON_KEY"]

_session: dict = {"token": None}


def login(email: str, password: str) -> str:
    r = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": SUPABASE_ANON},
        json={"email": email, "password": password}, timeout=10,
    )
    if r.status_code != 200:
        return "❌ Đăng nhập thất bại"
    _session["token"] = r.json()["access_token"]
    return "✅ Đã đăng nhập"


def ask(image: Image.Image, question: str, question_type: str, choices_text: str):
    if not _session["token"]:
        yield "❌ Đăng nhập trước đã", "", ""
        return
    if image is None or not question.strip():
        yield "❌ Cần cả ảnh và câu hỏi", "", ""
        return

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    data = buf.getvalue()
    sha = hashlib.sha256(data).hexdigest()

    choices = [c.strip() for c in choices_text.split("\n") if c.strip()] or None
    if question_type == "multiple_choice" and (not choices or len(choices) < 2):
        yield "❌ Multiple choice cần ít nhất 2 lựa chọn", "", ""
        return

    h = {"Authorization": f"Bearer {_session['token']}"}
    yield "⏳ Đang tạo job...", "", ""

    r = requests.post(f"{API_URL}/jobs", headers=h, json={
        "question": question.strip(), "question_type": question_type,
        "choices": choices, "image_sha256": sha,
        "image_content_type": "image/png", "image_bytes": len(data),
    }, timeout=30)

    if r.status_code not in (200, 201):
        yield f"❌ {r.status_code}: {r.text[:300]}", "", ""
        return

    body = r.json()
    job_id = body["job_id"]

    if body["duplicate"]:
        # Đây là idempotency đang hoạt động, và đáng để khoe trong demo.
        yield f"♻️ Đã hỏi câu này rồi (job {job_id[:8]}) — trả kết quả cũ, không chạy lại GPU", "", ""
    else:
        yield f"⏫ Đang upload... (job {job_id[:8]})", "", ""
        up = requests.put(body["upload_url"], data=data,
                          headers={"Content-Type": "image/png"}, timeout=60)
        if up.status_code != 200:
            yield f"❌ Upload lỗi: {up.status_code}", "", ""
            return

    t0 = time.time()
    last = None
    while time.time() - t0 < 1800:
        jr = requests.get(f"{SUPABASE_URL}/rest/v1/jobs",
                          params={"id": f"eq.{job_id}", "select": "*"},
                          headers={"apikey": SUPABASE_ANON, **h}, timeout=10)
        rows = jr.json()
        if not rows:
            yield "❌ Không thấy job", "", ""
            return
        job = rows[0]

        if job["status"] != last:
            last = job["status"]
            elapsed = int(time.time() - t0)
            hint = ""
            if job["status"] == "submitted" and elapsed > 60:
                # Nói trước điều này, đừng để người xem tưởng demo treo.
                hint = "\n\n💤 Endpoint đang ngủ (scale-to-zero, $0 khi rảnh). Khởi động mất ~8-12 phút. Đây là thiết kế, không phải lỗi."
            yield f"⏳ `{job['status']}` ({elapsed}s){hint}", "", ""

        if job["status"] == "completed":
            trace = "\n".join([
                f"job_id:        {job['id']}",
                f"inference_id:  {job['inference_id']}   ← bằng job_id: correlation",
                f"model:         {job['model_version']}",
                f"prompt:        {job['prompt_version']}",
                f"parse_status:  {job['parse_status']}",
                f"tokens:        {job['prompt_tokens']} vào / {job['output_tokens']} ra",
                f"inference:     {(job.get('timings_ms') or {}).get('inference', 0):.0f} ms",
                f"end-to-end:    {int(time.time() - t0)} s",
                f"finish_reason: {job['finish_reason']}",
            ])
            yield (f"✅ **{job['parsed_answer']}**",
                   job["raw_output"] or "", trace)
            return

        if job["status"] == "failed":
            yield (f"❌ Thất bại: `{job['error_code']}`\n\n{job['error_message']}",
                   "", f"job_id: {job['id']}")
            return

        time.sleep(3)

    yield "⏱️ Quá thời gian chờ", "", ""


with gr.Blocks(title="FinChart VLM") as demo:
    gr.Markdown("""
    # FinChart VLM — Hỏi đáp biểu đồ tài chính

    Upload biểu đồ, đặt câu hỏi. Xử lý bất đồng bộ trên AWS SageMaker
    (Qwen2.5-VL-7B trên GPU A10G).

    **Request đầu tiên mất 8–12 phút** nếu endpoint đang ngủ. Đó là scale-to-zero
    đang làm việc: GPU tốn $0 khi rảnh. Các request sau chỉ mất vài giây.
    """)

    with gr.Row():
        email = gr.Textbox(label="Email", scale=2)
        password = gr.Textbox(label="Mật khẩu", type="password", scale=2)
        login_btn = gr.Button("Đăng nhập", scale=1)
    login_status = gr.Markdown()
    login_btn.click(login, [email, password], login_status)

    with gr.Row():
        with gr.Column():
            image_in = gr.Image(type="pil", label="Biểu đồ tài chính")
            question_in = gr.Textbox(label="Câu hỏi", lines=2,
                                     placeholder="Quý nào có doanh thu cao nhất?")
            type_in = gr.Radio(["qa", "true_false", "multiple_choice"],
                               value="qa", label="Loại câu hỏi")
            choices_in = gr.Textbox(label="Lựa chọn (mỗi dòng một cái, chỉ cho multiple choice)",
                                    lines=4, visible=False)
            type_in.change(lambda t: gr.update(visible=(t == "multiple_choice")),
                           type_in, choices_in)
            ask_btn = gr.Button("Hỏi", variant="primary")

        with gr.Column():
            answer_out = gr.Markdown(label="Đáp án")
            raw_out = gr.Textbox(label="Output thô của model", lines=3)
            trace_out = gr.Textbox(label="Inference trace", lines=10)

    ask_btn.click(ask, [image_in, question_in, type_in, choices_in],
                  [answer_out, raw_out, trace_out])

if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0", server_port=7860)
```

**Kịch bản quay video (5 phút):**

| Phút | Nội dung | Điểm cần nói |
|---|---|---|
| 0:00 | Kiến trúc | Supabase control plane + AWS inference |
| 0:30 | `describe-endpoint` → 0 instance | "GPU đang ngủ, $0/giờ" |
| 0:45 | Upload chart + hỏi | API trả job_id **ngay** |
| 1:00 | Dashboard: backlog 1, HasBacklogWithoutCapacity → 1 | Alarm đang đánh thức endpoint |
| 1:15 | Trong lúc chờ: nói về async, cold start | Đây là đánh đổi có chủ ý |
| 9:00 | Đáp án hiện ra kèm trace | inference_id = job_id |
| 9:30 | Hỏi lại đúng câu đó | ♻️ trả ngay, không đụng GPU — **idempotency** |
| 10:00 | `trace-job.sh <job_id>` | Một ID xuyên 4 dịch vụ |
| 10:30 | `terraform destroy -target=module.inference` | Thu hồi GPU có kiểm soát |

> **Đừng cắt bỏ đoạn chờ cold start.** Nó là bằng chứng cho một quyết định kiến trúc mà bạn đã đưa ra một cách có ý thức và đã ghi vào ADR-001. Che giấu nó khiến demo trông giống trò ảo thuật; giải thích nó khiến bạn trông giống một kỹ sư.

---

## 10. T9 — Tài liệu cuối (S3-A7, A8, A10)

### 10.1. `docs/architecture-final.md`

Phải khớp **tài nguyên Terraform thực tế**, không phải ý định ban đầu.

```bash
terraform state list > docs/evidence/resource-inventory.txt
```

Cấu trúc:
1. Deployment diagram (mọi resource có trong `state list`)
2. Sequence diagram (bản Sprint 1, sửa theo thực tế đã build)
3. Security boundary (IAM role thật, RLS policy thật, đường đi của secret)
4. **Sai lệch so với architecture-v1** — mục quan trọng nhất; cái gì đổi và vì sao
5. Tóm tắt ADR

Bảng bắt buộc phải có:

| Cái gì đổi so với architecture-v1 | Vì sao |
|---|---|
| <ví dụ: thêm reaper Lambda> | Hai trạng thái kẹt được xác định ở Sprint 1 cần cơ chế thoát |
| <ví dụ: SNS include_inference_response_in> | Bớt một lượt GET S3 cho result-handler |
| ... | |

### 10.2. `README.md`

```markdown
# FinChart VLM — Distributed Inference Infrastructure

Hạ tầng cloud phân tán cho hỏi đáp biểu đồ tài chính bằng Vision-Language Model.
Khai báo hoàn toàn bằng Terraform.

[kiến trúc — 1 sơ đồ]

## Đây là cái gì

Upload biểu đồ tài chính, đặt câu hỏi, nhận đáp án của Qwen2.5-VL-7B chạy
trên GPU AWS. Xử lý bất đồng bộ: API trả job ID ngay, GPU chạy nền, kết quả
đẩy về qua Supabase Realtime.

Đóng góp chính nằm ở **hạ tầng**, không phải model: IaC, luồng job bất đồng bộ,
tích hợp xuyên dịch vụ, least-privilege IAM, observability, failure recovery.

## Nhanh gọn

| | |
|---|---|
| Model | Qwen2.5-VL-7B-Instruct (Apache 2.0) trên vLLM |
| Compute | SageMaker Async, ml.g5.2xlarge, scale-to-zero |
| Control plane | Supabase (Postgres + Auth + RLS + Realtime) |
| IaC | Terraform (S3, ECR, Lambda×4, SNS×3, SQS, SageMaker, CloudWatch) |
| Chi phí idle | **$0** |
| Cold start | 8–12 phút (đánh đổi có chủ ý — xem ADR-001) |
| Accuracy | <x>% trên FinChart-Bench subset (n=<N>) |

## Bắt đầu

Xem [deployment-guide.md](docs/deployment-guide.md). Tóm tắt:

```bash
# 0. Prereq: AWS CLI, Terraform ≥1.6, Docker+GPU, Supabase CLI, quota ml.g5.2xlarge
cd infrastructure/bootstrap && terraform init && terraform apply

# 1. Database
supabase link --project-ref <ref> && supabase db push

# 2. Storage + registry
cd infrastructure && terraform init
terraform apply -target=module.storage -target=module.registry

# 3. Model lên S3 (~40 phút)
huggingface-cli download Qwen/Qwen2.5-VL-7B-Instruct --local-dir ./models/qwen2.5-vl-7b-instruct
aws s3 sync ./models/qwen2.5-vl-7b-instruct/ s3://$(terraform output -raw models_bucket)/models/qwen2.5-vl-7b-instruct/

# 4. Image (~30 phút)
./scripts/build-image.sh $(terraform output -raw ecr_repository | cut -d/ -f2)

# 5. Deploy (~30 phút)
./scripts/build-lambda-layer.sh && ./scripts/build-lambdas.sh
terraform apply -var="image_tag=$(git rev-parse --short HEAD)"

# 6. Smoke test
eval "$(terraform output -raw smoke_test_env)"
pytest tests/integration -v -s

# 7. Teardown GPU khi xong
terraform destroy -target=module.inference
```

## Cấu trúc repo

```
finchart/            Module dùng chung — notebook VÀ container import cùng code này
inference/           Container SageMaker (Dockerfile + serve.py)
lambdas/             create-job, submit-job, result-handler, reaper
infrastructure/      Terraform (bootstrap/ + modules/)
supabase/migrations/ Schema, RLS, state machine, RPC
notebooks/           EDA + baseline (Sprint 1)
tests/               unit, integration, reliability
demo/                Gradio UI
docs/                Kiến trúc, ADR, báo cáo
scripts/             build, deploy, trace, benchmark
```

## Tài liệu

| | |
|---|---|
| [architecture-final.md](docs/architecture-final.md) | Kiến trúc như đã build |
| [adr/001-sagemaker-async.md](docs/adr/001-sagemaker-async.md) | Vì sao SageMaker Async |
| [deployment-guide.md](docs/deployment-guide.md) | Từ 0 tới chạy |
| [functional-benchmark.md](docs/functional-benchmark.md) | Kết quả chất lượng |
| [reliability-test.md](docs/reliability-test.md) | Kịch bản lỗi |
| [cloud-cost.md](docs/cloud-cost.md) | Chi phí thực tế |
| [observability.md](docs/observability.md) | Trace và gỡ rối |
| [final-report.md](docs/final-report.md) | Báo cáo đầy đủ |

## Giới hạn đã biết

- Cold start 8–12 phút từ 0 instance
- Concurrency 1 mỗi instance (vLLM `LLM` class không thread-safe — xem ADR-001)
- Chạy trên FinChart-Bench subset <N> sample, không phải toàn bộ
- Single region, không autoscale nâng cao
- Fallback ECS chỉ ghi nhận trong ADR, không triển khai
```

### 10.3. `docs/final-report.md`

| Mục | Nội dung | Lấy từ |
|---|---|---|
| 1. Bối cảnh | Vì sao VLM + chart tài chính, vì sao trọng tâm là hạ tầng | proposal §1 |
| 2. Bài toán và scope | Must/should/nice, ngoài scope | proposal §2, §6 |
| 3. Kiến trúc | Cuối cùng, kèm ADR | S3-A7, S1-A6 |
| 4. Triển khai | Sprint 1→3, quyết định then chốt | 3 guide này |
| 5. Kiểm thử | Functional + reliability + concurrency | S3-A3, S3-A4 |
| 6. Kết quả | Accuracy, completion, cost, agreement | S3-A3, S3-A5 |
| 7. Giới hạn | Trung thực, cụ thể | dưới đây |
| 8. Future work | | dưới đây |

**Mục 7 — viết cho ra hồn, đây là chỗ đọc kỹ nhất:**

```markdown
## 7. Giới hạn

### Model và đánh giá
- Đánh giá trên <N>/<tổng> sample FinChart-Bench, chọn theo chart_id với seed 42.
  Không phải toàn bộ benchmark.
- Quy tắc chấm QA (so số, tolerance tương đối 5%) là quy ước của dự án, không
  phải chuẩn chính thức của FinChart-Bench. Số accuracy KHÔNG so sánh trực tiếp
  được với các con số trong paper.
- Một model duy nhất. Không so sánh kiến trúc — cố ý, theo proposal §6.4.
- Chạy một lần mỗi sample. `temperature=0` cho đầu ra tất định nhưng chưa
  kiểm chứng bằng nhiều lần chạy.

### Hệ thống
- Concurrency 1 mỗi instance. Số throughput không phản ánh giới hạn của model
  mà phản ánh quyết định serialize ở ADR-001.
- Cold start 8–12 phút. Chấp nhận được với đề tài này, không chấp nhận được
  với sản phẩm thật.
- max_instance_count = 1. Chưa kiểm chứng scale ngang.
- Single region, single AZ. Không có HA.
- Chưa test tải quá <N> job đồng thời.

### Bảo mật
- Lambda Function URL để `authorization_type = NONE` và tự verify JWT trong
  handler. Hoạt động đúng, nhưng đẩy quyết định auth vào code ứng dụng thay vì
  vào tầng hạ tầng. Production nên dùng API Gateway + Lambda authorizer.
- CORS `allow_origins = ["*"]`. Chấp nhận cho demo, không cho production.
- Verify JWT bằng cách gọi `/auth/v1/user` của Supabase: thêm một round-trip
  và một phụ thuộc runtime vào Supabase Auth trên đường ghi. Đánh đổi lấy việc
  Lambda không cần thư viện crypto. Xem Sprint 2 §8.1.
- Không có WAF, không rate limit ngoài giới hạn concurrency của Lambda.

### Chi phí
- Đơn giá lấy tại <ngày>, region ap-southeast-1. Giá thay đổi.
- Chi phí mỗi request phụ thuộc mạnh vào kiểu dùng: chạy liên tục thì cold
  start phân bổ đều, chạy lẻ thì mỗi request nuốt trọn một cold start.
```

**Mục 8 — sắp theo giá trị thật, không phải theo độ hào nhoáng:**

```markdown
## 8. Future work

Xếp theo (giá trị / công sức), giảm dần:

1. **Cache theo image_sha256 + question** — hạ tầng đã sẵn: contract đã mang
   image_sha256, idempotency key đã tồn tại. Thêm bảng cache và tra trước
   khi invoke. Tiết kiệm GPU thật cho workload lặp lại. ~1 ngày.
2. **Chuyển sang AsyncLLMEngine** — gỡ bỏ ràng buộc concurrency 1, cho phép
   nâng max_concurrent_invocations_per_instance. Đây là nút thắt throughput
   lớn nhất hiện tại. ~2 ngày.
3. **Verify JWT tại chỗ bằng JWKS cache** — bỏ round-trip trên đường ghi.
   Cần thư viện crypto → Lambda phải đóng gói bằng container image. ~1 ngày.
4. **Structured output** (JSON schema constrained decoding của vLLM) — đẩy
   strict parse rate lên gần 100%, bỏ được nhánh "recovered" trong parser. ~1 ngày.
5. **API Gateway + authorizer** thay Function URL — auth thuộc về hạ tầng. ~1 ngày.
6. **Quantization benchmark** (AWQ/INT4) — mở đường xuống g5.xlarge, giảm ~40%
   chi phí GPU. Cần đo lại chất lượng. ~2 ngày.
7. **Deterministic calculator** cho câu hỏi số học — VLM đọc số từ chart, code
   làm phép tính. Nhiều khả năng đây là cách nâng QA accuracy hiệu quả nhất. ~3 ngày.
8. **Multi-region / autoscale nâng cao** — ngoài scope, và với workload này
   là over-engineering.
```

---

## 11. Cổng nghiệm thu cuối (proposal §15)

| # | Tiêu chí thành công | Bằng chứng | ☐ |
|---|---|---|---|
| 1 | VLM trả lời FinChart-Bench qua hệ thống trên AWS | `functional-benchmark.md` | ☐ |
| 2 | Job bất đồng bộ + lưu kết quả và inference trace | job records + `test_concurrency` | ☐ |
| 3 | Validation, timeout, retry, idempotency hoạt động | `reliability-test.md` | ☐ |
| 4 | Terraform plan/apply + hướng dẫn destroy; migration version hóa | S3-A1, S3-A2, `supabase/migrations/` | ☐ |
| 5 | Báo cáo accuracy, job completion, inventory, cost | S3-A3, S3-A5 | ☐ |
| 6 | Ít nhất một failure-recovery được kiểm chứng | `test_worker_restart_mid_job` | ☐ |
| 7 | Terraform + tài liệu + demo tái lập được | S3-A8, S3-A9 | ☐ |

**Cổng chi tiết (proposal §9 Sprint 3):**

| Yêu cầu | Bằng chứng | ☐ |
|---|---|---|
| Chạy end-to-end trên AWS theo tài liệu | người khác deploy theo README | ☐ |
| Bằng chứng functional quality | S3-A3 | ☐ |
| Bằng chứng deployment reproducibility | destroy+apply, kết quả khớp | ☐ |
| Resource inventory | `terraform state list` | ☐ |
| Cost | S3-A5 | ☐ |
| Reliability cơ bản | S3-A4 | ☐ |
| Xử lý đúng request trùng | `test_duplicate_request_no_second_inference` | ☐ |
| Xử lý đúng inference failure | `test_corrupt_image_fails_cleanly` | ☐ |
| Xử lý đúng callback failure | `test_duplicate_sns_notification_is_idempotent` | ☐ |
| Kết luận rõ về deployment architecture + trade-off | ADR-001 + final report | ☐ |

**Tất cả 10 artifact S3-A1..A10 tồn tại:** ☐

---

## 12. Lịch 2 tuần

| Ngày | Việc | Ra cái gì |
|---|---|---|
| 1 | T1 module observability, apply | dashboard sống |
| 2 | T1 `trace-job.sh`, Logs Insights queries | S3-A6 |
| 3 | T2 reaper (SQL + Lambda + schedule) | job không kẹt được nữa |
| 4 | **M3.1 – Observability Ready** | | 
| 5 | T3 benchmark runner, chạy thử `--limit 20` | script chạy |
| 6 | T3 chạy full subset (~2-3 giờ), phân tích agreement | S3-A3 |
| 7 | T7 plan/destroy-plan, chu trình update, CI | S3-A1, S3-A2 |
| 8 | **M3.2 – Infrastructure Reproducible** | |
| 9 | T4 reliability test (không destructive) | nửa S3-A4 |
| 10 | T4 test destructive + T5 concurrency | S3-A4 xong |
| 11 | **M3.3 – Reliability Validated** + T6 cost | S3-A5 |
| 12 | T8 demo + quay video | S3-A9 |
| 13 | T9 architecture-final + README | S3-A7, S3-A8 |
| 14 | T9 final report + **M3.4 – Final Release** | S3-A10, tag release |

> Ngày 6 chạy full benchmark: khởi động rồi đi làm việc khác. 300 sample × ~15s tuần tự ≈ 75 phút cộng cold start. Đừng ngồi nhìn.
>
> Ngày 10 dồn các test destructive vào một chỗ là có chủ ý: chúng làm endpoint chao đảo (update-endpoint, sửa env Lambda). Chạy chung một buổi rồi trả mọi thứ về nguyên trạng, thay vì rải rác cả tuần và tự hỏi vì sao test khác đột nhiên đỏ.

---

## 13. Gỡ rối

### Dashboard rỗng nhưng job vẫn chạy

Bạn đang dùng `Invocations`. Async endpoint không publish nó. Đổi sang `InvocationsProcesssed` (ba chữ `s`).

### Endpoint không tự thức dậy, backlog cứ tăng

Alarm `HasBacklogWithoutCapacity` chưa gắn với step scaling policy.

```bash
aws cloudwatch describe-alarms --alarm-names finchart-vlm-dev-has-backlog-without-capacity \
  --query 'MetricAlarms[0].{State:StateValue,Actions:AlarmActions}'
```

`Actions` rỗng → alarm không làm gì cả. Kiểm tra `alarm_actions` trong Terraform.

### Reaper giết oan job đang chạy bình thường

`SUBMITTED_TIMEOUT_MINUTES` quá thấp. Nó phải > `InvocationTimeoutSeconds` (15 phút) + cold start tối đa (~10 phút). Để 45.

### Agreement rate thấp mà accuracy vẫn ổn

Cloud và baseline cho đáp án khác nhau nhưng cùng đúng/sai tỷ lệ như nhau. Nghĩa là có gì đó khác giữa hai môi trường. Kiểm tra theo thứ tự:

```bash
# 1. Container có đúng version không?
curl -s <endpoint>/invocations ... | jq '.model_version, .prompt_version, .engine_config'
# So với data/predictions-baseline.jsonl
jq -s '.[0] | {model_version, prompt_version, engine_config}' data/predictions-baseline.jsonl
```

Thủ phạm hay gặp: `max_pixels` trong `config.py` bị sửa sau khi chạy baseline, nhưng chưa chạy lại baseline.

### Budget alert không tới

Subscription email cần **bấm xác nhận thủ công**. Terraform tạo được subscription nhưng không xác nhận hộ.

```bash
aws sns list-subscriptions-by-topic --topic-arn <alarm-topic> \
  --query 'Subscriptions[].SubscriptionArn'
```

Thấy `PendingConfirmation` → vào hòm thư bấm link.

### `terraform destroy` treo ở endpoint

Endpoint đang `Updating`. Chờ nó về `InService` rồi mới destroy. Với `max_instance_count = 1` và quota = 1, update có thể kẹt vì SageMaker cần chỗ cho instance mới trước khi giết instance cũ — thêm một lý do nữa để xin quota = 2.

### Cost Explorer không thấy tag

Tag phải được **kích hoạt** làm cost allocation tag trong Billing console, và mất tới 24 giờ để dữ liệu xuất hiện. Kích hoạt `CostCenter` ngay ngày 1 của Sprint 3, đừng đợi tới ngày 11 mới phát hiện chưa có dữ liệu.

---

## 14. Điều đáng nói nhất trong buổi bảo vệ

Đề tài này không phải "chúng tôi chạy được một VLM". Ai cũng chạy được một VLM trong một notebook.

Đề tài này là: **chúng tôi biến một notebook thành một hệ thống phân tán, đúng đắn, quan sát được, và tái lập được — rồi chứng minh từng tính từ đó bằng bằng chứng.**

Ba thứ đáng khoe nhất, theo thứ tự:

1. **`InferenceId = job_id`.** Một dòng trong `submit-job/handler.py` khiến toàn bộ vấn đề correlation biến mất. Không bảng mapping, không race, và trace được một job xuyên 4 dịch vụ bằng một chuỗi UUID. Kể câu chuyện về phương án thay thế (để SageMaker tự sinh ID, rồi phải lưu mapping ngược, rồi có cửa sổ race) — nó cho thấy bạn đã thấy vấn đề trước khi nó cắn.

2. **State machine nằm ở DB, không ở Lambda.** SNS giao at-least-once. Result Lambda *sẽ* chạy hai lần. Việc chống trùng được đẩy về `UPDATE ... WHERE status NOT IN ('completed','failed')` — một câu lệnh atomic của Postgres — chứ không phải một cái `if` trong Python. Chỉ ra `test_duplicate_sns_notification_is_idempotent`, đặc biệt là đoạn phát lại một notification *failed* cho job đã *completed*.

3. **$0 khi rảnh, và bạn biết chính xác vì sao.** Real-time endpoint bị loại vì một giới hạn kỹ thuật cứng (60s ở `/invocations`), không phải vì cảm tính. Scale-to-zero là hệ quả kéo theo. Cold start 8-12 phút là cái giá, được ghi rõ trong ADR-001 từ tuần 2, không phải một lời bào chữa nghĩ ra ở tuần 6.

Và nếu ai đó hỏi "sao không dùng Bedrock cho nhanh": vì như thế thì không còn đề tài nào cả. Đề tài là hạ tầng.
