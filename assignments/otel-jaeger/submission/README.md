# Observability cho AI agent

```text
Client --HTTP/traceparent--> agent --HTTP/traceparent--> weather tool
                               |                            |
                               +---------- OTLP ------------+
                                             |
                                      OTel Collector ----traces----> Jaeger
                                             |
                                        spanmetrics
                                             |
                                         Prometheus <--- Jaeger Monitor
```

Từ thư mục này chạy `docker compose up -d --build`. Agent ở http://localhost:8000, Jaeger ở http://localhost:16686 và Prometheus ở http://localhost:9090. Để chạy script kiểm tra: từ thư mục `assignments/otel-jaeger`, chạy `python check_assignment.py`. Dừng stack bằng `docker compose down`.

Ví dụ request: `curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d '{"query":"weather","fault":null}'`. Thay `fault` bằng `tool_error`, `tool_timeout` hoặc `llm_error` để tạo lỗi. Sau khi có traffic, chọn `ai-agent-service` trong Jaeger; chờ Prometheus scrape trước khi xem Monitor.

Trace context được truyền bằng W3C propagator của OpenTelemetry. Dữ liệu câu hỏi không được ghi vào span. Các token counts là số mô phỏng; LLM và thời tiết cũng là mock. Trace trong Jaeger dùng bộ nhớ, sẽ mất khi container dừng. Cấu hình không có TLS chỉ phù hợp với lab cục bộ.

Đã chạy `python check_assignment.py --json submission/check-result.json`: **67/67 tự động**, **10/10 gợi ý**; 23 điểm chấm tay do giảng viên quyết định. Kết quả chi tiết lưu ở [check-result.json](check-result.json). Không tự suy ra tổng điểm 100.

Trace bình thường có cả hai service, tool SERVER nằm dưới agent CLIENT:

![Trace bình thường](screenshots/normal_trace.png)

Trace `tool_error` có ba lần gọi tool và các span lỗi màu đỏ:

![Trace lỗi](screenshots/error_trace.png)

Monitor có latency, error rate và request rate; ảnh chụp sau khi phát traffic bình thường xen lỗi (error rate 13% tại thời điểm chụp):

![Jaeger Monitor](screenshots/monitor.png)

Các ảnh là giao diện thật của stack cục bộ. Trace ID dùng để chụp có trong `check-result.json`; sau khi restart Jaeger, trace trong bộ nhớ sẽ mất. Không ghi nội dung câu hỏi, email hay số điện thoại vào attribute/event/span name. Exception dùng thông báo cố định và không chứa câu hỏi.

Cấu hình tham khảo: [Jaeger v2 configuration](https://www.jaegertracing.io/docs/2.2/deployment/configuration/), [OTel SDK environment variables](https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/). Code và tài liệu có hỗ trợ của OpenAI Codex; học viên cần tự kiểm chứng trước khi nộp.
