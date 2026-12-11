# Báo cáo Day 25: SRE cho dịch vụ LLM

**Nguyễn Đình Minh · MSSV 2A202603867**
Môi trường đo: Apple M3, 8 lõi logic, macOS 27.0.1 arm64, Python 3.13.3. Chạy ngày 11/12/2026, seed 25. Provider là mô phỏng chạy cục bộ; kết quả phản ánh máy đo này.

## Phần A: SLI, SLO và baseline

**A1. Chọn chỉ số.** Availability được tính bằng số request HTTP 200 chia tổng số request. Với trải nghiệm streaming, tôi theo dõi riêng TTFT để biết người dùng chờ bao lâu đến token đầu, và TPOT để biết câu trả lời tiếp tục xuất hiện nhanh hay chậm. Tổng thời gian còn phụ thuộc số token đầu ra nên không thể thay thế cả hai chỉ số này.

SLO giữ nguyên: availability ≥ 99% trong 30 ngày và TTFT p95 ≤ 800 ms. `good_rate` là tỷ lệ request vừa thành công vừa đạt TTFT; chỉ nhìn p95 của request thành công sẽ bỏ qua những request bị từ chối. Các lượt tải ngắn dùng để kiểm tra hành vi, chưa đủ chứng minh SLO của một tháng.

**A2. Kiểm tra baseline.** Trong [baseline.json](../results/baseline.json), cả 137 request đều thành công và đạt TTFT, p50/p95/p99 lần lượt là 129,7/226,2/313,3 ms. TPOT p50 là 9,79 ms/token và p95 là 10,10 ms/token. Tính lại từ [baseline.requests.jsonl](../results/baseline.requests.jsonl) cho cùng p95 226,2 ms:

```python
import json
from pathlib import Path
rows = [json.loads(s) for s in Path("results/baseline.requests.jsonl").read_text().splitlines()]
xs = sorted(r["ttft_ms"] for r in rows if r["status"] == 200)
p95 = xs[min(len(xs) - 1, int(0.95 * len(xs)))]
```

Đây là quy ước lấy phần tử ở chỉ số `int(0.95*n)` của harness, không nội suy. Dùng một quy ước percentile khác có thể ra kết quả hơi lệch. Có thể chạy `python3 submission/verify_results.py` để tính lại và đối chiếu tự động.

**A3. Error budget.** Ba mươi ngày có `30 × 24 × 60 = 43.200` phút. Với SLO 99%, budget tương đương `43.200 × 1% = 432` phút. Nếu lưu lượng đều 300 request/phút, tổng cộng có 12.960.000 request và cho phép 129.600 request lỗi. Với lưu lượng thay đổi, budget theo request không thể quy thẳng sang thời gian gián đoạn mà không xét lượng request từng phút.

## Phần B: Resilience dưới chaos

**B1. Đo từng bước.** Mỗi ô dưới đây ghi **success (%) / TTFT p95 (ms) / amplification**. Các bản policy trung gian nằm trong `submission/experiments/`; dữ liệu được sinh bằng `lab.py chaos --policy ... --out ...`.

| Thay đổi | errors | outage | ratelimit |
|---|---|---|---|
| Starter (`results/before/chaos.json`) | 76.81 / 157.4 / 1.000 | 0.00 / không có / 1.000 | 85.19 / 279.9 / 1.000 |
| Thêm retry và backoff (`results/retry/chaos.json`) | 100.00 / 247.7 / 1.290 | 0.00 / không có / 3.000 | 85.19 / 272.1 / 1.000 |
| Thêm fallback (`results/fallback/chaos.json`) | 100.00 / 177.8 / 1.290 | 100.00 / 140.1 / 4.000 | 85.19 / 221.3 / 1.148 |
| Thêm breaker và giới hạn tải, bản cuối (`results/chaos.json`) | 100.00 / 168.0 / 1.290 | 100.00 / 124.1 / 1.435 | 85.19 / 188.8 / 1.086 |

Chỉ thêm retry không cứu được outage và đẩy amplification lên 3,0; thêm fallback cứu được toàn bộ request nhưng amplification lên 4,0. Breaker đưa con số này xuống 1,435 trong bản cuối. Đây là lý do không dừng ở giải pháp tăng retry. Các bước được chạy riêng nên chênh lệch TTFT nhỏ còn chịu ảnh hưởng lịch luồng và tải máy.

Retry gồm tối đa ba lần gọi mỗi model. Thời gian chờ là full jitter trong khoảng `0..min(150 ms, 25 ms × 2^(attempt−1))`. Hai lần chờ đầu có tổng trần 75 ms, giúp tránh đồng loạt gọi lại mà vẫn chừa thời gian cho TTFT. Timeout mỗi lần gọi là 2 giây để giải phóng request khi provider mất phản hồi; đây là giới hạn tài nguyên, không phải cam kết giữ TTFT dưới 800 ms khi gặp timeout.

Fallback sang `fallback-small` giúp duy trì trả lời khi model chính ngừng hoạt động. Breaker mở sau bốn lỗi liên tiếp, chờ một giây rồi chỉ cho một request thăm dò; thành công thì đóng, thất bại thì mở lại. Khóa bảo vệ trạng thái khi nhiều luồng truy cập. Gateway chỉ hỏi breaker trước vòng retry của mỗi model, nên một số retry đã bắt đầu vẫn chạy sau khi mạch mở; amplification vì thế không giảm ngay về 1.

**B2. Lỗi được retry.** Tôi retry 502, 503 và 504 vì đây có thể là lỗi tạm thời của upstream. Không retry 400, 401, 403 hoặc 404: request, thông tin xác thực hay endpoint cần được sửa trước. Gọi lại nguyên trạng chỉ tăng tải. Việc gọi LLM có thể tính phí nhiều lần; hệ thống thật cần xét idempotency và không phát lại phần câu trả lời đã gửi cho khách.

**B3. Quota và TTFT.** Bản cuối không retry 429 trong luồng tương tác. Hàm backoff vẫn tôn trọng `retry-after` nếu được gọi, nhưng `is_retryable(429)` trả `False`, nên gateway không chờ quota để thử lại trên cùng model. Với prompt dài 72 token, quota 15.000 token/phút chỉ nạp đủ khoảng `250/72 = 3,47 request/giây`, thấp hơn mức gửi 8 request/giây. Burst ban đầu giúp tỷ lệ thành công của bài đo ngắn cao hơn khả năng duy trì lâu dài.

Đối chứng [chờ quota](../results/wait_quota/chaos.json) chỉ thay đổi việc cho retry 429, giữ các thiết lập còn lại như bản cuối:

| Chính sách | Success | Good rate | TTFT p95 | Amplification |
|---|---:|---:|---:|---:|
| Chờ `retry-after` rồi thử lại | 90.12% | 79.01% | 2125.4 ms | 1.272 |
| Bản cuối, không retry 429 | 85.19% | 85.19% | 188.8 ms | 1.086 |

Chờ quota tăng success nhưng kéo p95 vượt 800 ms và giảm tỷ lệ request vừa thành công vừa đúng hạn. Tôi ưu tiên phản hồi tương tác đúng hạn, chấp nhận trả lỗi sớm cho phần tải vượt quota; công việc batch có thể dùng hàng đợi và thử lại sau. Cả hai bản đều chưa đạt availability 99% trong kịch bản này.

Hai model dùng chung bucket theo API key trong provider, nên đổi model không tạo quota mới. Harness vẫn thử fallback sau lỗi 429; số lần gọi thừa này là giới hạn của luồng gateway hiện tại. Bản production nên dừng hoặc hoãn request trước khi thử model khác nếu biết chúng dùng chung quota. Hook breaker hiện chỉ nhận thành công/thất bại nên cả 429 cũng có thể làm mở mạch model; khi triển khai thật cần phân biệt lỗi theo key với lỗi của toàn model.

## Phần C: Công bằng giữa tenant và load shedding

**C1. Bucket và sức chứa.** Tôi chọn refill 9 request/giây mỗi tenant và burst 16. Refill đủ cho tenant bình thường 8 request/giây, còn burst hấp thụ dao động Poisson; bản baseline cuối không mất request nào. Trong bài fairness, dòng `shop` được cấu hình 5 request/giây nhưng mẫu thực tế chỉ có 36 request trong 10 giây. Cộng với tenant ồn đã bị giới hạn về khoảng 9 request/giây, tải duy trì gần sức chứa khoảng 14–16 request/giây của model chính. Burst không phải công suất được bảo đảm: giới hạn 12 request đang xử lý sẽ chặn phần tải dồn vượt sức chứa.

**C2. Từ chối sớm.** So sánh [bản gốc](../results/before/fairness.json) và [bản cuối](../results/fairness.json):

| Tenant | Good rate trước → sau | TTFT p95 trước → sau |
|---|---:|---:|
| shop | 11,11% → 91,67% | 9.974,0 → 321,0 ms |
| noisy | 4,92% → 31,80% | 9.963,0 → 504,2 ms |

Bản cuối nhận 33/36 request của `shop`, từ chối sớm ba request bằng 503. Với `noisy`, 97/305 request thành công, 200 request bị bucket trả 429 và tám request bị shedding trả 503. Cả 130 request được phục vụ đều đạt TTFT. Các lỗi do shedding có `total_ms` làm tròn 0,0 ms trong [fairness.requests.jsonl](../results/fairness.requests.jsonl), thay vì giữ hàng đợi gần 10 giây như p95 của `shop` ở bản gốc. Tỷ lệ thành công chung vẫn chỉ 38,12%; shedding bảo vệ công việc đã nhận, không làm biến mất tải dư hay tăng công suất.

Tôi dùng số request đang xử lý làm tín hiệu shedding. Không dùng p95 gần đây như công tắc chặn tuyệt đối vì harness chỉ cập nhật mẫu này khi request thành công: nếu chặn hết request vì một mẫu chậm cũ, gateway có thể không có mẫu mới để tự phục hồi. Giới hạn 12 cũng chỉ mang tính gần đúng do gateway đọc bộ đếm và tăng bộ đếm ở hai vùng khóa khác nhau.

**C3. Nhiều replica.** Ba gateway có bucket độc lập sẽ cho cùng một tenant dùng tối đa khoảng 27 request/giây và burst tổng 48, tùy cách cân bằng tải. Cần quota dùng chung, chẳng hạn Redis với Lua cập nhật refill và trừ token nguyên tử. Với LLM thật, nên đặt ngân sách theo token đầu vào và đầu ra dự kiến, rồi đối soát lượng dùng thực tế; cùng số request nhưng prompt dài hơn nhiều vẫn có thể vượt TPM.

## Phần D: Capacity, đầu gối, Little's law

**D1. Tải open-loop.** Dữ liệu từ [ramp bản gốc](../results/before/ramp.csv) và [ramp bản cuối](../results/ramp.csv):

| Offered (req/s) | Goodput gốc (req/s) | Goodput cuối (req/s) | TTFT p95 cuối (ms) |
|---:|---:|---:|---:|
| 4 | 3,50 | 3,50 | 163,1 |
| 8 | 6,33 | 6,33 | 242,5 |
| 12 | 11,83 | 11,67 | 464,3 |
| 16 | 6,50 | 15,00 | 534,8 |
| 20 | 4,50 | 15,00 | 545,2 |
| 24 | 5,50 | 15,00 | 565,1 |
| 28 | 3,00 | 15,33 | 557,4 |

Bản gốc bắt đầu sụp goodput ở bậc 16 request/giây. Sau khi sửa, goodput giữ quanh 15 request/giây khi tải tiếp tục tăng. Theo định nghĩa riêng của `first_step_below_slo_rps`, mốc giảm từ 16 xuống 12 vì ở bậc 12 đã từ chối 1/71 request, làm `good_rate` còn 98,59%, thấp hơn 99%. Mốc này phản ánh cả admission control, không có nghĩa công suất vật lý giảm. Ở bậc 28, goodput đạt 15,33 request/giây, bằng 100% mức lớn nhất đo được, nhưng chỉ phục vụ tốt 51,98% tổng request đến.

Mỗi bậc chỉ chạy sáu giây, request đến theo Poisson và lượng mẫu nhỏ. Offered là tốc độ cấu hình; không nhất thiết bằng chính xác số request thực tế chia sáu. Kết quả chưa phải phép đo ổn định dài hạn.

**D2. Định luật Little.** `main-large` có sáu decode slot. Với 32 token đầu ra, thời gian phục vụ danh định khoảng `0,12 + 31 × 0,008 = 0,368 giây`, suy ra trần lý tưởng `6/0,368 = 16,30 request/giây`. Từ log baseline cuối, thời gian lưu trung bình đo tại gateway là 0,4423 giây, cho ước lượng bảo thủ `6/0,4423 = 13,57 request/giây`. Giá trị này gồm cả chờ và chi phí HTTP; nó không phải phép đo riêng thời gian chiếm slot.

Goodput lớn nhất 15,33 nằm giữa hai ước lượng. Ở tốc độ đó, thời gian phục vụ danh định cho `L = 15,33 × 0,368 = 5,64` slot, gần mức sáu slot. Không dùng TTFT một mình làm W vì slot còn bận trong suốt quá trình sinh token. Phép so sánh này là kiểm tra độ hợp lý; harness chưa cung cấp số đo chính xác thời gian chiếm slot dưới tải bão hòa.

**D3. Kế hoạch cho 60 request/giây.** Nếu lấy peak đo được và giả định cân bằng hoàn hảo, cần ít nhất `ceil(60/15,33) = 4` replica provider. Bốn replica gần như không còn dự phòng. Với mức khai thác mục tiêu 70%, kế hoạch là `ceil(60/(15,33 × 0,7)) = 6` replica, giả định các replica có slot và quota độc lập, cùng phần cứng, cùng độ dài prompt/đầu ra.

Đề xuất ban đầu sáu gateway, mỗi gateway giới hạn 12 request đang xử lý. Với W baseline 0,4423 giây, Little cho khoảng `60 × 0,4423 = 26,54` request đồng thời; còn khi tạm lấy W bảo thủ 0,8 giây thì cần 48, dưới tổng giới hạn 72. Mốc 0,8 giây ở đây là giả định về thời gian lưu để lập kế hoạch, không suy ra từ SLO TTFT. Chưa có benchmark nhiều replica; cần kiểm tra CPU gateway, cân bằng tải, quota dùng chung và khả năng mất một replica trước khi chốt. Nếu 60 request/giây tập trung vào một tenant thì phải điều chỉnh quota tenant có chủ đích.

## Phần E: Cảnh báo, runbook, postmortem

**E1. Các cửa sổ cảnh báo.** Một rule chỉ bắn khi burn rate của cả cửa sổ dài và ngắn cùng vượt ngưỡng. Với 30 ngày, tỷ lệ budget theo thời gian đều được tính bằng `burn × số phút cửa sổ dài / 43.200`:

| Rule | Cửa sổ dài/ngắn | Burn | Budget tương đương |
|---|---:|---:|---:|
| page-fast | 60/5 phút | 14,4 | 2% trong một giờ |
| page-slow | 360/30 phút | 6 | 5% trong sáu giờ |
| ticket-chronic | 4.320/360 phút | 1 | 10% trong ba ngày |

[alerts.json](../results/alerts.json) ghi nhận `fast_burn` được page sau 34 phút, `slow_burn` sau 273 phút và `chronic` được ticket sau 2.200 phút. Không page `chronic` hay `blip`; `noise_pages = 0`. Các tỷ lệ budget thực tế tăng thêm so với nền lần lượt là 4,66%, 2,40%, 19,13% và 0,29% cho fast, slow, chronic và blip. Chúng khác phép quy đổi thời gian đều vì timeline có lưu lượng ngày/đêm và lỗi ngẫu nhiên. Budget trong kết quả là phần tăng thêm sau khi trừ mức lỗi nền 0,1%.

**E2. Runbook cho page-fast.**

1. **Xác nhận phạm vi:** xem burn ở cả 60 phút và năm phút, availability, goodput, TTFT p95 và số request. Tách theo tenant, model và status để phân biệt lỗi provider với 429 của bucket hoặc 503 do shedding. `/healthz` chỉ cho biết process còn sống; `/readyz` trong harness chỉ phản ánh trạng thái draining.
2. **Tìm đường đi của request:** tra `correlation_id`, `tenant`, `status`, `reason`, `model`, `fallback`, `attempts`, `ttft_ms`, `tpot_ms`, `total_ms`. Xem `provider_calls`, `amplification` và `fallback_share` trong summary. Đối chiếu span qua `trace_id` và các thuộc tính `gen_ai.*`; harness ghi span ra JSONL, chưa tự xuất chúng vào Jaeger.
3. **Giảm tác động:** nếu model chính lỗi, kiểm tra fallback hoạt động và breaker đã ngắt phần tải lỗi; kiểm tra chất lượng câu trả lời khi chuyển model. Nếu amplification tăng, giảm số lần thử. Nếu một tenant chiếm tải, siết quota tenant đó. Giữ shedding để không tích hàng đợi. Nếu là 429 từ provider, kiểm tra token/quota; chuyển model dùng chung key không giải quyết được giới hạn này.
4. **Thực hiện thay đổi:** sửa cấu hình qua quy trình triển khai và thay process có kiểm soát; harness không có API đổi policy nóng. Đưa instance vào draining khi thay thế, quan sát lại các chỉ số sau từng bước. Tăng replica chỉ khi xác định thiếu slot và upstream còn quota.
5. **Escalate:** báo người phụ trách provider/nền tảng ngay khi cả model chính và dự phòng đều lỗi hoặc xuất hiện dấu hiệu mất an toàn dữ liệu; phối hợp với người phụ trách sản phẩm nếu giảm chất lượng ảnh hưởng nghiệp vụ. Nếu sau 10 phút giảm thiểu mà burn ngắn chưa giảm, mở phối hợp xử lý sự cố. Mốc 10 phút là quy trình đề xuất, chưa được thử nghiệm trong replay.
6. **Đóng sự cố:** burn ngắn về dưới ngưỡng, availability và TTFT trở lại mục tiêu ít nhất 15 phút, không còn hàng đợi tăng hay amplification bất thường. Cảnh báo dài có thể còn giữ dấu vết sự cố cũ. Ghi lại thay đổi, mức budget đã tiêu và công việc cần theo dõi.

**E3. Postmortem: fast_burn.**

**Tóm tắt và tác động.** Trong replay, sự cố bắt đầu tại phút 7.800, kéo dài 60 phút và có tỷ lệ lỗi cấu hình 25%. Kết quả cho thấy phần lỗi tăng thêm tiêu 4,66% error budget tháng. Đây là sự cố tổng hợp, không phải gián đoạn thật của hệ thống khách hàng.

**Timeline.** Phút 7.800: bắt đầu tăng lỗi. Phút 7.834: page đầu tiên, trễ 34 phút so với lúc bắt đầu. Phút 7.860: kết thúc khoảng lỗi được chèn. Replay chỉ đánh giá cảnh báo; không có bằng chứng đã thực hiện giảm thiểu hay số liệu thời điểm phục hồi sau một thay đổi vận hành.

**Nguyên nhân và yếu tố góp phần.** Nguyên nhân trực tiếp có thể xác nhận là lịch chèn lỗi trong mô phỏng. Giả thuyết cho hệ thống thật là upstream giảm khả năng phục vụ trong khi gateway vẫn nhận tải bình thường. Muốn xác nhận cần log theo model, lỗi upstream, quota, số slot và lịch triển khai. Không quy kết sự cố cho thao tác của một cá nhân khi chưa có bằng chứng.

**Điều làm tốt.** Cặp cửa sổ phát hiện được sự cố và không gọi trực vì blip ba phút hay các spike rời rạc. **Điều cần cải thiện.** Độ trễ 34 phút vẫn đáng kể; phép thử chưa đánh giá chất lượng fallback, phản ứng người trực hoặc khả năng khôi phục. Không thể coi replay cảnh báo là bằng chứng giảm được tác động sự cố.

**Hành động tiếp theo.** Người phụ trách gateway bổ sung dashboard amplification, goodput và fallback theo tenant trong ba ngày; người phụ trách provider bổ sung đo hàng đợi, quota và thời gian chiếm slot trong một tuần; người phụ trách SRE tổ chức diễn tập theo runbook và đo thời gian giảm tác động trong một tuần; người phụ trách sản phẩm xây bộ kiểm chất lượng fallback trước khi dùng rộng rãi. Đây là phân công và thời hạn đề xuất tính từ buổi rà soát sau sự cố.
