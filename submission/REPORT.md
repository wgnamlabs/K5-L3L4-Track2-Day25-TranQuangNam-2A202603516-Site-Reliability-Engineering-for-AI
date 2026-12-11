# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: Trần Quang Nam · MSSV: 2A202603516 

Máy đo: Intel Core i7-14650HX, 16 lõi/24 luồng; Windows 11 Home 10.0.26200; Python 3.13.17. Có dịch vụ Docker khác hoạt động khi đo. Lab dùng mock, không cần CUDA.

## Phần A: SLI, SLO và baseline

A1. Availability SLI = request 200 / tổng request. Latency SLI là phân phối TTFT của request thành công, p95 ≤800 ms. Good rate tính thành công và TTFT trong ngưỡng. TTFT phản ánh chờ bắt đầu, TPOT phản ánh tốc độ sinh sau token đầu; gộp chúng che khuất nút thắt queue/retry và decode. SLO là mục tiêu; SLA là cam kết có hậu quả hợp đồng.

A2. `results/baseline.json`: 137 request, success 1,0, p95 TTFT 187,3 ms, p95 TPOT 8,98 ms. Tự kiểm từ `baseline.requests.jsonl`: lọc status 200, sort ttft_ms, lấy phần tử int(0.95*137)=130 (0-based), được 187,3 ms. Percentile nội suy có thể khác cách chọn của harness. Span trong `baseline.spans.jsonl` ghim GenAI semconv v0.1.0. Mẫu 15 giây không chứng minh SLO 30 ngày.

A3. 30×24×60×1%=432 phút tương đương. Ở tải cố định 300 req/phút: 43.200×300×1%=129.600 request lỗi. Với tải thay đổi, budget request không tương đương downtime theo phút.

## Phần B: Resilience dưới chaos

B1. Mỗi ô: success / p95 TTFT ms / amplification. Bằng chứng `results/before/chaos.json` và `results/chaos.json`.

| Policy | errors | outage | ratelimit |
|---|---|---|---|
| Starter | 0,7681 / 167,1 / 1,000 | 0 / không có / 1,000 | 0,8519 / 194,3 / 1,000 |
| Cuối | 0,9855 / 206,0 / 1,275 | 1,0000 / 112,1 / 1,174 | 0,8272 / 1091,7 / 0,975 |

Hai lần thử/model; full jitter U(0,min(0.2,0.05*2**(attempt-1))); cộng retry-after khi có. Breaker mở sau 3 lỗi liên tiếp, sau 2 giây cho một probe; thành công đóng, thất bại mở lại. Khoá bảo vệ state trước nhiều thread. Fallback-small nhanh hơn nhưng có đánh đổi chất lượng; outage fallback share 100%. Timeout mỗi provider call 2 giây. Gateway frozen có thể tiếp tục retry của request đã được nhận dù breaker vừa mở.

Đo bổ sung từng bước (cùng SLO, chưa bật bucket/shedding), bằng chứng `results/stages/{retry,breaker,fallback}/chaos.json`:

| Thay đổi tích luỹ | errors | outage | ratelimit |
|---|---|---|---|
| Retry + full jitter | 0.942 / 213.7 / 1.232 | 0.0 / None / 2.0 | 0.8889 / 1130.9 / 1.173 |
| Thêm circuit breaker | 0.7101 / 176.3 / 0.928 | 0.0 / None / 0.174 | 0.8272 / 1102.4 / 0.877 |
| Thêm fallback | 1.0 / 177.8 / 1.29 | 1.0 / 100.6 / 1.174 | 0.8025 / 354.5 / 0.963 |

Retry giúp lỗi ngẫu nhiên nhưng không cứu model sập và tăng amplification. Breaker giảm lời gọi tới model chết, nhưng chưa có fallback thì availability thấp; thêm fallback phục hồi outage. Bucket/shedding ở policy cuối bảo vệ tài nguyên dưới tải cao. Các lượt khác nhau có thứ tự thread/RNG khác nên không dùng chênh lệch nhỏ để kết luận nhân quả chắc chắn. Các policy thử là bản của policy cuối với admission tắt, bật lần lượt retry, breaker, fallback; không nhận biết scenario.

B2. Retry 429, 500, 502, 503, 504 vì có thể tạm thời. Không retry 400/401 và 4xx cố định vì dữ liệu/quyền không tự sửa, chỉ tăng tải. Production cần idempotency và tránh retry stream đã gửi token.

B3. Retry-after thường ≥1 giây nên tự nó vượt TTFT 800 ms. Success ratelimit giảm 0,8519→0,8272, p95 tăng 194,3→1091,7 ms; p99 mới 2088,4 ms. Không có bằng chứng retry cứu success tổng khi cùng bật breaker/admission. Policy tôn trọng header và chấp nhận độ trễ cho một số request. Production cần deadline truyền vào hook để fail fast nếu không đủ thời gian; không cắt retry-after rồi gọi sớm. Gateway lab giới hạn sleep 30 giây, không suy rộng với header dài hơn.

## Phần C: Công bằng giữa tenant và load shedding

C1. Provider 6 slot, request 32 output token: thời gian lý tưởng 0,12+31×0,008=0,368 giây, capacity khoảng 16,3 req/s. Tenant rate 9 req/s cho tải thường 8 đi qua, burst 14 chịu burst Poisson ngắn; cap 10 in-flight hạn chế queue. Tổng nhiều tenant vẫn vượt capacity nên cần admission chung.

C2. `results/before/fairness.json` → `results/fairness.json`: shop good 0,1111→0,9444; p95 9973,3→279,5 ms. Noisy good 0,0492→0,3115; mới có 202 request 429, 8 request 503. Shop vẫn có 2 request 503. Từ chối sớm tránh queue dài và bảo vệ request được nhận; lỗi bị từ chối vẫn tính availability.

C3. Ba replica với bucket riêng có thể cấp gần 3 lần quota. Production cần bucket chung theo tenant, Redis Lua nguyên tử, chính sách khi Redis lỗi và quota input/output token cùng chi phí, không chỉ request; ưu tiên hoặc queue riêng để tenant thường không bị chiếm cap chung.

## Phần D: Capacity, đầu gối, Little's law

D1. Goodput req/s từ `results/before/ramp.csv` và `results/ramp.csv`:

| Offered | Starter | Cuối |
|---:|---:|---:|
| 4 | 3,50 | 3,50 |
| 8 | 6,33 | 6,33 |
| 12 | 11,83 | 11,50 |
| 16 | 15,50 | 16,17 |
| 20 | 6,33 | 15,67 |
| 24 | 7,33 | 16,00 |
| 28 | 3,00 | 16,17 |

Starter queue tăng rõ sau bậc 16; ở 28 TTFT p95 5395,8 ms, policy 433,9 ms. Theo định nghĩa harness good_rate<0,99, first_step_below_slo_rps là 16 trước và 12 sau (`ramp_meta.json` tương ứng). Admission làm success giảm sớm dù TTFT của request thành công thấp. Goodput 28 bằng 100% max 16,17, vượt ngưỡng 80%. Open-loop Poisson không chờ phản hồi, tránh che quá tải như closed-loop; bậc 6 giây ngắn, cần lặp khi lập kế hoạch thật.

D2. Little L=λW: lý tưởng W≈0,368 s, S=6 cho λ≈16,3 req/s, gần max goodput 16,17. Từ baseline đo được: p50 TTFT 134,8 ms +31×p50 TPOT 8,7 ms≈404,5 ms, λ≈14,8. Đây là xấp xỉ từ hai percentile, không phải mean thời gian chiếm slot; overhead/queue khiến không khớp tuyệt đối ramp.

D3. Dùng 14,8 req/s/provider thận trọng: tối thiểu ceil(60/14,8)=5 provider; headroom 20% cần ceil(60/(14,8×0,8))=6. Giả định request/32 token giống lab, quota/slot độc lập và cân bằng đều. Chưa đo gateway riêng nên chưa khẳng định số chính xác: bắt đầu ít nhất 2 để dự phòng, benchmark rồi tăng để công suất có headroom đạt 60 req/s. Bucket phải chia sẻ, cap điều chỉnh theo pool provider.

## Phần E: Cảnh báo, runbook, postmortem

E1. Budget tháng 720 giờ. Burn 14,4 trong 1 giờ tiêu 2%; 6 trong 6 giờ tiêu 5%; 1 trong 72 giờ tiêu 10%, giả định tải đều. Cửa sổ ngắn 5/30/360 phút giúp tắt khi hồi phục; cả dài và ngắn phải vượt ngưỡng. `results/alerts.json`: fast page sau 34 phút, slow 273 phút, chronic ticket 2200 phút và không page, blip không page, noise_pages=0. Tải ngày/đêm làm budget thực khác công thức tải đều.

E2. Runbook page-fast:

1. On-call xác nhận hai cửa sổ burn. Xem availability, goodput, TTFT p95, provider 429/503, inflight và fallback share theo tenant/model; kiểm tra deployment gần đây, health/readiness.
2. Dùng correlation_id tìm tenant, status, reason, model, fallback, attempts, ttft_ms, total_ms và span tương ứng. Phân biệt tenant_rate_limit/shed/breaker_open/provider lỗi. Không thu prompt/PII.
3. Provider chính lỗi: xác nhận fallback chạy và chất lượng chấp nhận được. Tenant ồn: siết quota và shed sớm. Có bằng chứng thay đổi gây lỗi thì rollback. Tránh tăng retry làm khuếch đại tải.
4. Escalate SRE lead/provider nếu kéo dài 10 phút sau giảm thiểu, fallback cũng hỏng hoặc budget tiếp tục cháy; cập nhật tác động theo tenant.
5. Đóng khi cả hai cửa sổ dưới ngưỡng và success/TTFT ổn định ít nhất 15 phút; lưu timeline và action items. Mốc 10/15 phút là đề xuất vận hành.

E3. Postmortem giả lập fast_burn (≤1 trang): bắt đầu phút 7800, kéo dài 60 phút, error ratio cấu hình 25%, tiêu thêm 4,66% budget tháng (`results/alerts.json`). Timeline: 7800 bắt đầu, 7834 page, 7860 kết thúc injection. Replay không mô phỏng người trực giảm thiểu. Giả thuyết provider suy giảm chưa được xác nhận; không có log nguyên nhân gốc. Tác động là request lỗi/budget, chưa có cơ sở quy thành số khách hàng thực. Điểm tốt: phát hiện fast/slow, không page blip. Cần cải thiện: thời gian phát hiện và deadline retry. Action đề xuất: SRE owner diễn tập runbook trong 7 ngày; gateway owner thêm deadline/phân loại 429 trong 14 ngày; observability owner bổ sung dashboard tenant/model trong 7 ngày. Owner là vai trò, cần gán người khi triển khai thật. Không quy lỗi cá nhân.

