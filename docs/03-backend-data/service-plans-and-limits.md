# Gói dịch vụ và giới hạn shop

Nền tảng bán gói dịch vụ cho shop; giá và con số giới hạn cụ thể do kinh doanh cấu hình trong dữ liệu gói, không hard-code trong mã nguồn. Tài liệu này định nghĩa cơ chế.

## Gói gồm gì

- Thời hạn: dùng thử (trial) và các gói trả phí theo tháng/năm; hết hạn có thời gian ân hạn trước khi khoá bán.
- Giới hạn quy mô: số danh mục/sản phẩm/biến thể đang hiển thị, số món kho, số nhân viên shop.
- Giới hạn vận hành: số đơn mỗi tháng, số lượt broadcast mỗi tháng, tần suất đối soát tự động.
- Tính năng theo gói: promo, referral, Mini App, API/webhook có thể chỉ mở ở gói cao hơn.

## Nguyên tắc áp giới hạn

1. Vượt giới hạn thì **chặn tạo mới** (sản phẩm/broadcast/nhân viên) và báo rõ cho chủ shop; không xoá dữ liệu, không chặn khách xem đơn cũ hay ticket bảo hành đang mở.
2. Hết hạn gói: bot ngừng nhận đơn/nạp mới sau ân hạn, dữ liệu giữ nguyên để gia hạn mở lại; khách vẫn xem được đơn và nội dung đã mua.
3. Đổi gói áp dụng ngay cho giới hạn cao hơn; hạ gói áp dụng từ kỳ sau hoặc khi shop tự giảm xuống dưới giới hạn mới.
4. Mọi thay đổi gói/khoá/mở shop ghi audit log và thông báo cho chủ shop trước khi có hiệu lực, trừ khoá khẩn cấp vì vi phạm.

## Quản trị nền tảng

Tạo shop, gán gói/dùng thử, gia hạn, khoá/mở và xem trạng thái kết nối thuộc vai quản trị nền tảng, tách khỏi quản trị shop ([BRD](../01-product/brd.md)). Thu phí gói dịch vụ của shop là quy trình kinh doanh riêng, không trộn với ví khách của shop.
