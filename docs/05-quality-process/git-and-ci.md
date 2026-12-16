# Quy ước git và CI

- Nhánh chính `main` luôn ở trạng thái triển khai được; làm việc trên nhánh tính năng, gộp qua pull request.
- Mỗi tính năng trong [catalog](../01-product/feature-catalog.md) là một issue; PR ghi rõ số tính năng và kiểm thử đã chạy. Lỗi/flake phát sinh tạo issue riêng, sửa xong ghi kết quả vào issue đó.
- Không commit secret thật, dữ liệu khách thật hay nội dung kho thật; `.env` nằm ngoài git, chỉ commit `.env.example` với giá trị giả.
- Migration Alembic đi kèm PR thay đổi CSDL, có đường lùi hoặc ghi rõ không lùi được và cách xử lý.
- CI tối thiểu: kiểm tra định dạng/lint, unit test, test service trên PostgreSQL, quét secret. CI đỏ không gộp trừ khi có quyết định rõ ràng ghi vào PR kèm việc theo dõi.
- Thay đổi hành vi người dùng thấy được cập nhật tài liệu liên quan và [CHANGELOG.md](../../CHANGELOG.md) trong cùng PR.
- Xoá nhánh/file, triển khai production và thay đổi gói dịch vụ của shop thật cần xác nhận của người phụ trách trước khi thực hiện.
