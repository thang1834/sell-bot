# BRD — yêu cầu nghiệp vụ sell-bot

## 1. Bối cảnh

Các shop bán sản phẩm số trên Telegram (tài khoản, slot team/family, key, credit, API token) hiện vận hành bằng bot đơn giản hoặc bảng tính: danh sách nút dài khó đọc, tồn kho cập nhật tay, đối soát chuyển khoản thủ công hoặc qua script gắn với bảng tính, dễ bán trùng món cuối cùng, không có sổ cái ví để tra soát khi khách khiếu nại.

sell-bot là bản nâng cấp của bot tiền thân `vcb-bot-gas` (Google Apps Script + Sheets): giữ cổng thanh toán VietQR/VCB đã có, thay nguồn sự thật bằng PostgreSQL, thêm danh mục/biến thể/bảo hành và giao diện bot chỉn chu. Đồng thời thiết kế **đa shop ngay từ đầu** để bán nền tảng cho shop khác, theo mô hình đã áp dụng ở LMS.

## 2. Mục tiêu

1. Khách mua hàng số trong Telegram trong vài lần bấm: xem thẻ sản phẩm, chọn biến thể, thanh toán bằng ví hoặc chuyển khoản QR, nhận hàng tự động ngay trong chat.
2. Chủ shop vận hành không cần bảng tính: quản lý danh mục/biến thể/kho/giá, xem đơn và doanh thu, xử lý bảo hành ngay trong bot.
3. Nền tảng cho thuê được: mỗi shop độc lập (bot, kho, ví, đơn, tài khoản nhận tiền), quản trị nền tảng quản lý shop và gói dịch vụ tách khỏi quản trị shop.
4. Tiền và kho không sai: không bán trùng, không cộng ví hai lần cho một giao dịch ngân hàng, mọi biến động số dư tra soát được qua sổ cái.

## 3. Đối tượng dùng

| Vai | Là ai | Việc chính |
|---|---|---|
| Khách hàng | Người mua trong bot của một shop | Xem hàng, nạp ví, mua, nhận hàng, báo lỗi/bảo hành |
| Chủ shop / nhân viên shop | Người vận hành một shop | Danh mục, kho, giá, đơn, bảo hành, broadcast, báo cáo của shop mình |
| Quản trị nền tảng | Đơn vị bán nền tảng | Tạo/khoá shop, gói dịch vụ/giới hạn, dùng thử/gia hạn, hỗ trợ shop |

Một người Telegram có thể là khách của nhiều shop và chủ của một shop khác; ví và lịch sử tách riêng từng shop.

## 4. Phạm vi

Trong phạm vi: sản phẩm số giao tự động từ kho, biến thể giao tay tuỳ chọn, ví theo shop + nạp chuyển khoản VietQR đối soát qua GAS của shop, đơn hàng, bảo hành/đổi/hoàn vào ví, promo, pre-order/nhận tin khi có hàng, broadcast, referral, báo cáo, gói dịch vụ nền tảng.

Ngoài phạm vi giai đoạn đầu: hàng vật lý/vận chuyển, thanh toán thẻ/crypto/Telegram Stars (chỉ xét ở GĐ3 theo nhu cầu thật), ứng dụng web quản trị riêng (quản trị trong bot trước; Mini App cửa hàng ở GĐ3), giữ mật khẩu ngân hàng của shop trên nền tảng (không bao giờ — xem [thanh toán VCB hybrid](../03-backend-data/payment-vcb-hybrid.md)).

## 5. Nguyên tắc nghiệp vụ

- **Cách ly tenant tuyệt đối:** mọi dữ liệu nghiệp vụ thuộc một `shop_id`; không màn hình, báo cáo hay API nào lẫn dữ liệu giữa các shop.
- **Ví riêng từng shop:** số dư không chuyển đổi giữa các shop; hoàn tiền mặc định hoàn vào ví của shop đó.
- **Biến thể là đơn vị bán:** giá, tồn kho, bảo hành và hình thức giao gắn ở biến thể, không gắn ở sản phẩm cha.
- **Thanh toán khớp mới giao:** chỉ giao hàng/cộng ví khi đối soát khớp mã và số tiền, hoặc khi trừ ví thành công trong transaction.
- **Chính sách hiển thị trước khi mua:** thời hạn, bảo hành và điều kiện đổi/hoàn hiện trên thẻ sản phẩm, không giấu sau khi thanh toán. Chi tiết: [chính sách bảo hành/hoàn tiền](warranty-refund-policy.md).
- **Shop chịu trách nhiệm hàng hoá của mình:** nền tảng cung cấp công cụ bán và đối soát; tính hợp lệ của sản phẩm do shop đăng bán thuộc trách nhiệm của shop.

## 6. Chỉ số thành công (đề xuất, cần chốt khi vận hành thật)

- Tỉ lệ đơn chuyển khoản được đối soát và giao tự động không cần can thiệp tay.
- Thời gian từ khi khách chuyển khoản tới khi nhận hàng.
- Số sự cố bán trùng/cộng ví trùng: mục tiêu bằng 0.
- Số shop hoạt động và tỉ lệ gia hạn gói dịch vụ.

## 7. Giả định cần xác nhận

- Cổng GAS đối soát VCB hiện còn chạy ổn định (đăng nhập không vướng captcha, chu kỳ trigger phù hợp) — chưa xác nhận tại thời điểm viết docs.
- Giá và giới hạn gói dịch vụ cụ thể do kinh doanh cấu hình, docs chỉ định nghĩa cơ chế ([gói dịch vụ](../03-backend-data/service-plans-and-limits.md)).
- Biến thể giao tay là tuỳ chọn mặc định bật trong thiết kế; Walter chưa chốt riêng ý này.
