# ADR-0001: Stack Python + aiogram 3 + PostgreSQL

Trạng thái: Đã chốt, 2026-12-16.

## Quyết định

Python với aiogram 3 cho bot, PostgreSQL làm nguồn sự thật, Redis cho FSM/cache/rate-limit, Alembic cho migration, Docker Compose để triển khai. Polling khi dev, webhook sau reverse proxy khi production. Định danh/comment mã nguồn tiếng Anh, chuỗi hiển thị vi/en.

## Lý do

Hệ sinh thái bot bán hàng Telegram trên GitHub chủ yếu là aiogram; vòng lặp sửa giao diện bot nhanh; port phần mã hoá đối soát VCB sau này khả thi trong Python. PostgreSQL cho transaction tiền/kho mà bảng tính không đảm bảo được.

## Hệ quả và đánh đổi

Cần kỷ luật kiểu dữ liệu và kiểm thử vì Python linh hoạt; một tiến trình multibot phải quản lý token/webhook nhiều shop cẩn thận. Rust đồng bộ với dự án khác của chủ dự án nhưng ít mẫu shop và chậm vòng lặp UX bot hơn.
