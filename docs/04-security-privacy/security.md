# Bảo mật

## Mã hoá bí mật

- Token bot từng shop, shared secret GAS và nội dung món kho lưu mã hoá đối xứng (AES-GCM hoặc tương đương) bằng khoá chính đặt ngoài CSDL qua biến môi trường/secret manager; CSDL bị lộ một mình không đọc được bí mật.
- Khoá chính không commit, không ghi log; quy trình xoay khoá phải mã hoá lại dữ liệu cũ trước khi bỏ khoá cũ. Mất khoá chính đồng nghĩa mất dữ liệu mã hoá — sao lưu khoá tách khỏi sao lưu CSDL.
- Thông tin đăng nhập ngân hàng không bao giờ vào hệ thống nền tảng; chỉ nằm trong Script Properties của shop ([payment-vcb-hybrid.md](../03-backend-data/payment-vcb-hybrid.md)).
- Không ghi nội dung kho, token, secret hay mật khẩu vào log/audit detail/thông báo lỗi.

## Phân quyền ba vai

| Vai | Được làm | Không được làm |
|---|---|---|
| Khách | Mua/nạp/xem đơn và ví của mình trong shop đang dùng | Xem dữ liệu khách khác hoặc shop khác |
| Chủ shop/nhân viên | Vận hành toàn bộ shop của mình theo vai owner/staff | Chạm dữ liệu shop khác, đổi gói dịch vụ |
| Quản trị nền tảng | Tạo/khoá shop, gói dịch vụ, trạng thái kết nối | Xem nội dung kho/ví khách trong luồng thường; hỗ trợ sâu cần shop cấp quyền tạm thời + audit |

Quyền kiểm tra ở service layer cho mọi thao tác, không dựa vào ẩn nút. `shop_id` suy ra từ bot/phiên, không nhận từ client ([callback-data.md](../02-design-bot/callback-data.md)).

## Chống lạm dụng

- Rate-limit theo người dùng và theo shop cho: bấm kiểm tra thanh toán, tạo đơn, nhập mã giảm giá, broadcast, gọi endpoint GAS. Rate-limiter HTTP theo API key có trần số bucket, dọn cửa sổ hết hạn và chỉ giữ bản băm của khoá trong bộ nhớ để key rác không làm phình tiến trình.
- Đầu vào web/API sai định dạng (body không phải JSON object, ID/số lượng/giới hạn phân trang sai kiểu hoặc vượt miền lưu trữ, khoá idempotency quá dài) bị từ chối bằng lỗi 4xx trước khi chạm logic nghiệp vụ.
- Endpoint GAS ký HMAC + timestamp + nonce chống gọi giả/gọi lại; webhook Telegram kiểm tra secret.
- Chặn khách theo shop; giới hạn số lượng mua theo biến thể; mã giảm giá giới hạn lượt dùng kiểm tra trong transaction.
- Xác thực đầu vào hội thoại (số lượng, số tiền nạp tối thiểu/tối đa) ở server, không tin client.

## Audit log

Ghi mọi hành động quản trị: đổi giá, nhập/huỷ kho, đổi/hoàn bảo hành, điều chỉnh ví thủ công, đổi gói, khoá/mở shop, xem món kho chưa bán, cấp quyền hỗ trợ. Audit log append-only, tra cứu theo shop/thời gian/người thực hiện.
