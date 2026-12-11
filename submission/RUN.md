# Chạy lại bài Day 25

Từ thư mục gốc của repo, dùng Python 3.11 trở lên:

```bash
python3 check_setup.py
python3 lab.py all
python3 submission/verify_results.py
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q tests
python3 -m labkit
```

`lab.py` mở cổng localhost cho gateway và provider. Nếu chạy trong môi trường hạn chế, cần cho phép mở cổng cục bộ.

Bài viết nằm ở [REPORT.md](REPORT.md), cấu hình ở [policy.py](policy.py), [slo.json](slo.json) và [alerts.json](alerts.json). Thư mục `results/` chứa kết quả cuối; `results/before/`, `results/retry/`, `results/fallback/` và `results/wait_quota/` chứa số đo đối chiếu. Chạy lại sẽ thay đổi số liệu theo thời gian xử lý thực tế của máy; cần cập nhật báo cáo nếu dùng kết quả mới.

Có thể tái hiện từng bước:

```bash
python3 lab.py all --policy submission/experiments/starter.py --out results/before
python3 lab.py chaos --policy submission/experiments/retry.py --out results/retry
python3 lab.py chaos --policy submission/experiments/fallback.py --out results/fallback
python3 lab.py chaos --policy submission/experiments/wait_quota.py --out results/wait_quota
```

Các kiểm thử mô tả hành vi bản khởi đầu dùng cấu hình mẫu riêng để vẫn kiểm được lỗi 503 và cảnh báo ngây thơ sau khi bản chính đã được cải thiện. Chạy đúng thư mục `tests/`; các script trong `demos/` cần hệ thống demo riêng đang hoạt động.

Bộ kiểm tra `labkit` gốc yêu cầu thêm mục ghi chú về công cụ hỗ trợ. Báo cáo hiện bỏ mục này theo yêu cầu, nên bộ kiểm tra hình thức sẽ báo thiếu một mục. Các kiểm tra còn lại về tệp frozen, policy, SLO, cảnh báo, dữ liệu và fingerprint đều đạt. Không sửa bộ kiểm tra để che khác biệt này.

Phạm vi bài này là lab SRE A–E. Bài OpenTelemetry + Jaeger trong `assignments/otel-jaeger/` có đề, hạ tầng Docker và cách chấm riêng.
