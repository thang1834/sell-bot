# ADR-0004: Thanh toán VCB hybrid qua GAS đối soát của từng shop

Trạng thái: Đã chốt, 2026-12-16.

## Quyết định

Khách chuyển khoản VietQR với mã duy nhất. GAS của từng shop đăng nhập VCB bằng thông tin trong Script Properties của shop và chỉ trả giao dịch khớp mã qua endpoint ký HMAC. sell-bot dedupe theo mã giao dịch ngân hàng và giao hàng/cộng ví trong một transaction. Sau này port client VCB vào backend sau cùng payment adapter khi đủ điều kiện kho bí mật theo shop.

## Lý do

Tái dùng cổng thanh toán đã có của chủ dự án, nền tảng không giữ mật khẩu ngân hàng của shop — điều kiện quan trọng để bán nền tảng. Payment adapter giữ đường thay implementation mà không đổi luồng đơn/ví/kho.

## Hệ quả và đánh đổi

Phụ thuộc Apps Script và cơ chế đăng nhập VCB không chính thức: quota, độ trễ, captcha có thể làm đối soát chậm/gãy. Giảm thiểu bằng worker gom đối soát, báo lỗi rõ ràng, đối soát thủ công và kế hoạch port ở GĐ3.
