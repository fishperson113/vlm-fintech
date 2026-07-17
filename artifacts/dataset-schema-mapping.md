# FinChart-Bench → schema nội bộ

Dataset: `Tizzzzy/FinChart-Bench`
Revision: `d3cea12aa1c5ccc5b5a891d28ce2a165a7ee45ff`
Ngày khảo sát: 2026-07-17
Sinh tự động bởi `notebooks/01_finchart_eda.ipynb` — đừng sửa tay.

## 0. Cấu trúc thật (khác với giả định ở guide §3.2)

`load_dataset("Tizzzzy/FinChart-Bench")` trả về **imagefolder**: chỉ `image` + `label`.
Không có cột `question`/`answer`/`type`, nên `COLUMN_MAP` của guide không áp dụng được.

Câu hỏi nằm ở 3 file JSON rời trong repo, `load_dataset()` không đọc:

| File | Số câu | Keys |
|---|---|---|
| `TF_data.json` | 2,384 | `image`, `question`, `answer` |
| `MC_data.json` | 2,350 | `image`, `question`, `choices`, `answer` |
| `QA_data.json` | 2,285 | `image`, `question`, `reasoning`, `answer` |

Thư mục ảnh: `TF_images/` (1,197), `MC_images/` (1,194),
`QA_images/` (1,154) — tổng 3,545.

**Quy tắc join:** `(label, basename)` sau khi **cắt hậu tố `_q<N>`** khỏi trường `image` của JSON.
JSON ghi `1243210261_13_crop_0_q1.jpg`; file thật là `1243210261_13_crop_0.jpg`.
Trung bình ~2 câu hỏi dùng chung 1 ảnh. Phải kèm `label` vì cùng tên file tồn tại ở cả 3 thư mục.

Kết quả join: **7,019/7,019** câu (100.0%).

## 1. Bảng map

| Field nội bộ (`finchart.dataset.Sample`) | Nguồn | Ghi chú |
|---|---|---|
| `sample_id` | tự sinh `f"{TF\|MC\|QA}-{image không đuôi}"` | vd `TF-1243210261_13_crop_0_q1`; JSON không có id |
| `chart_id` | basename ảnh đã cắt `_q<N>`, bỏ `.jpg` | vd `1243210261_13_crop_0`; gom cả TF+MC+QA cùng biểu đồ |
| `image_sha256` | `image_sha256(PIL.Image)` | tính khi cần; EDA dùng `chart_id` nên không tính cho cả 7,019 dòng |
| `question` | `<JSON>.question` | |
| `question_type` | **thư mục ảnh** (`label`), không phải một cột | `TF_images→true_false`, `MC_images→multiple_choice`, `QA_images→qa` |
| `choices` | `MC_data.json.choices` | **dict** `{"A":…,"B":…,"C":…,"D":…}`, không phải list. Luôn đúng 4 lựa chọn. Sort key rồi lấy value → list |
| `ground_truth` | `<JSON>.answer` | TF: `"True"/"False"` → hạ về `"true"/"false"`. MC: chữ cái `"A".."D"`. QA: **số** (int/float) → `str()` |

Trường có trong JSON nhưng **không** vào `Sample`: `QA_data.json.reasoning` (chain-of-thought
của người ra đề). Không đưa vào prompt — đó là đáp án.

## 2. Giá trị thật của question_type

```
question_type
true_false         2384
multiple_choice    2350
qa                 2285
```

## 3. Bất thường phải biết

- **MC `answer` không phải lúc nào cũng là chữ cái.** 2 dòng ghi thẳng *giá trị*
  của lựa chọn. Đã map ngược bằng so khớp value → letter. Bỏ: 0.
- **QA `answer` là số trần, không đơn vị.** Đơn vị nằm trong câu hỏi (vd `"...gross profit ($M)..."`
  → `answer: 140` nghĩa là 140 triệu). Khoảng giá trị: `-792` … `4.2e+09`,
  median `31`. Có 5 đáp án bằng 0 và
  54 đáp án âm.
  → **Prompt QA phải ép số trần.** Câu chữ *"including its unit"* ở guide §4.2 sẽ làm model trả
  `"140 million"`, `to_number()` nhân 1e6, so với truth `140` ra sai.
- **Ảnh trùng giữa các thư mục.** Cùng `chart_id` xuất hiện ở TF/MC/QA với cùng nội dung ảnh
  → `image_sha256` **không** phân biệt được sample; chỉ dùng làm `chart_id`.
- **`types.txt`** cho loại biểu đồ (15 loại). Không phủ hết:
  54/7,019 dòng → `"unknown"`.

## 4. Mốc đoán bừa

| Nhóm | Đa số | Đoán ngẫu nhiên |
|---|---|---|
| true_false | 50.4% (`true`) | 50.0% |
| multiple_choice | 41.6% (`C`) | 25.0% |

Model phải vượt rõ cột "Đa số" thì mới coi là đang thật sự đọc biểu đồ.
