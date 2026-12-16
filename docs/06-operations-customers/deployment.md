# Triển khai VPS/Docker

Tài liệu định hướng vận hành; lệnh cụ thể chỉ viết khi khung ứng dụng GĐ0 tồn tại và đã chạy thử, tránh hướng dẫn giả.

## Hình dung triển khai

- Docker Compose trên một VPS: ứng dụng bot/worker, PostgreSQL, Redis, reverse proxy HTTPS cho webhook Telegram.
- Webhook production có secret riêng; polling chỉ dùng khi phát triển.
- Biến môi trường/secret đặt ngoài git; ứng dụng fail-fast khi thiếu hoặc còn giá trị giả.
- Sao lưu PostgreSQL tự động hằng ngày ra nơi lưu tách biệt; khoá mã hoá sao lưu riêng ([privacy-and-backup.md](../04-security-privacy/privacy-and-backup.md)).

## Nguyên tắc vận hành

1. Triển khai theo phiên bản có ghi changelog; migration chạy trước khi mở bản mới nhận update, có kế hoạch lùi.
2. Healthcheck cho ứng dụng, CSDL, Redis và hàng đợi worker; cảnh báo khi đối soát GAS lỗi liên tục theo shop.
3. Log tập trung, không chứa secret/nội dung kho; tra cứu theo shop và mã đơn.
4. Nâng cấp không làm mất đơn đang chờ: payment intent và giữ hàng trong CSDL sống qua restart; worker tiếp tục đối soát/thả hàng sau khi lên lại.
5. Shop mới mở bán bằng cấu hình trong CSDL, không cần triển khai lại ứng dụng.
