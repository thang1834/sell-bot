# Onboarding shop mới

Mục tiêu: chủ shop tự mở bán được trong một buổi, không cần nền tảng giữ mật khẩu ngân hàng của shop.

## Các bước

1. **Tạo shop trên nền tảng:** quản trị nền tảng tạo shop, gán gói dùng thử/trả phí, cấp quyền chủ shop theo tài khoản Telegram.
2. **Tạo bot của shop:** chủ shop tạo bot qua BotFather, dán token vào luồng onboarding; hệ thống kiểm tra token, lưu mã hoá, gắn webhook. Token không gửi qua kênh chat thường với người hỗ trợ.
3. **Thông tin nhận tiền:** nhập số tài khoản Vietcombank và tên chủ tài khoản hiển thị trên QR VietQR; kiểm tra QR mẫu đúng số tiền/nội dung.
4. **Triển khai GAS đối soát của shop:** chủ shop triển khai bản Apps Script đối soát vào tài khoản Google của mình theo hướng dẫn từng bước ở [gas-reconciler/README.md](../../gas-reconciler/README.md) (dán `Code.gs`, đặt Script Properties gồm thông tin đăng nhập VCB + shared secret + hằng số giao thức, deploy Web App, lấy endpoint), rồi dán endpoint vào onboarding. Nền tảng chỉ nhận endpoint + shared secret, không nhận mật khẩu ngân hàng. Chi tiết hợp đồng: [payment-vcb-hybrid.md](../03-backend-data/payment-vcb-hybrid.md).
5. **Kiểm tra kết nối:** bot trả lời `/start`, endpoint GAS trả lời đúng chữ ký HMAC với yêu cầu thử (`gas-reconciler/test-request.py`, kỳ vọng `not_found`), chạy `scripts/smoke_test.py` trên VPS phải PASS toàn bộ, đối soát thử một giao dịch nhỏ nếu shop đồng ý. Deploy thử một shop từ đầu: [deployment.md](deployment.md).
6. **Dựng hàng hoá:** tạo danh mục, sản phẩm, biến thể (thời hạn/bảo hành/hình thức giao/giá), nhập kho hàng loạt, xem thẻ sản phẩm như khách.
7. **Mua thử và mở bán:** chủ shop tự mua một món giá nhỏ bằng ví/chuyển khoản, kiểm tra giao hàng và thông báo, rồi bật trạng thái mở bán.

## Khi onboarding trục trặc

- Token bot sai/bot đã gắn shop khác: báo rõ, không ghi đè shop đang hoạt động.
- GAS không trả lời/sai chữ ký: shop vẫn dựng hàng hoá được nhưng chưa mở thanh toán chuyển khoản; ví nội bộ và giao tay vẫn cấu hình được.
- Chưa có tài khoản VCB: shop chưa dùng được đối soát tự động; không dùng chung tài khoản nhận tiền của shop khác.
