# Quyền riêng tư, sao lưu và dữ liệu khách

## Dữ liệu thu thập tối thiểu

- Khách: mã Telegram, tên hiển thị, username (nếu có), ngôn ngữ, lịch sử đơn/ví/bảo hành tại shop. Không thu thập số điện thoại/email nếu luồng bán không cần.
- Shop: thông tin liên hệ chủ shop, số tài khoản nhận thanh toán hiển thị trên QR, cấu hình GAS (endpoint + secret mã hoá). Không thu thập mật khẩu ngân hàng.
- Nội dung kho là tài sản của shop, mã hoá khi lưu, chỉ giải mã để giao cho khách mua hoặc chủ shop xem có audit.

## Quyền của khách và shop

- Khách xem được đơn, ví và ticket của mình; yêu cầu xoá dữ liệu cá nhân xử lý theo chính sách nền tảng, giữ lại bản ghi giao dịch tối thiểu phục vụ đối soát/tranh chấp theo thời hạn công bố.
- Shop xuất được dữ liệu của mình (danh mục, đơn, khách, sổ cái) khi rời nền tảng; nội dung kho chưa bán xuất qua kênh an toàn có xác thực chủ shop.
- Broadcast phải có lối từ chối nhận và tôn trọng lựa chọn đó ngay lập tức.

## Sao lưu và khôi phục

- Sao lưu PostgreSQL tự động hằng ngày, giữ nhiều mốc, lưu tách khỏi máy chạy chính; khoá mã hoá sao lưu riêng, không để cùng nơi với bản sao CSDL.
- Kiểm chứng khôi phục định kỳ trên môi trường thử: khôi phục được CSDL, giải mã được mẫu kho/token bằng khoá sao lưu, bot thử trả lời.
- Redis chỉ giữ trạng thái tạm (FSM/cache/rate-limit), mất Redis không mất dữ liệu nghiệp vụ.
- Sự cố mất dữ liệu tiền/kho: dừng bán của shop bị ảnh hưởng, đối chiếu sổ cái với giao dịch ngân hàng trước khi mở lại; không tự bịa số dư.
