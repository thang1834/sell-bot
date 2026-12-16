# DESIGN — nguyên tắc giao diện bot

Mục tiêu: đẹp và rõ hơn hẳn các bot bán hàng mẫu hiện nay (nút một cột dài, chữ bị cắt, giá và tồn kho dồn vào nhãn nút, hết hàng vẫn bấm được, mỗi bước spam một tin nhắn mới). Chi tiết màn hình: [docs/02-design-bot/screens-and-buttons.md](docs/02-design-bot/screens-and-buttons.md).

## Nguyên tắc

1. **Một tin nhắn sống.** Điều hướng sửa tin nhắn tại chỗ (`editMessageText`/`editMessageMedia`) thay vì gửi tin mới. Tin nhắn mới chỉ dùng cho sự kiện thật: giao hàng, nạp tiền thành công, thông báo bảo hành, broadcast.
2. **Thẻ sản phẩm, không phải dòng chữ.** Mỗi sản phẩm/biến thể có ảnh (nếu shop đặt), tên, mô tả ngắn, giá, tồn kho, thời hạn, bảo hành và hình thức giao trình bày thành thẻ; nút bấm chỉ chứa hành động ngắn gọn.
3. **Nút hai cột, nhãn ngắn.** Danh mục và biến thể xếp hai cột; nhãn nút không chứa giá + tồn kho dài dòng, không để Telegram cắt chữ. Số lượng chọn bằng hàng nút số.
4. **Luôn biết mình đang ở đâu.** Breadcrumb dạng `Trang chủ › Danh mục › Sản phẩm` trong nội dung thẻ, kèm nút Quay lại và Menu chính ở mọi màn hình sâu.
5. **Hết hàng thì không mua được.** Biến thể hết kho hiển thị trạng thái hết hàng, nút mua bị thay bằng nút đăng ký nhận tin khi có hàng (pre-order/notify), không để khách bấm vào ngõ cụt.
6. **Tìm kiếm, lọc, phân trang.** Danh mục dài có tìm kiếm theo tên, lọc theo danh mục/trạng thái còn hàng, phân trang cố định số mục mỗi trang kèm nút Trước/Sau và chỉ số trang.
7. **Xác nhận trước khi trừ tiền.** Mua bằng ví luôn có màn hình xác nhận ghi rõ sản phẩm, biến thể, số lượng, tổng tiền và số dư sau khi trừ. Không trừ ví chỉ bằng một lần bấm từ danh sách.
8. **Tiền và thời gian nhất quán.** Tiền định dạng `160.000đ`, thời gian theo múi giờ Việt Nam `dd/MM/yyyy HH:mm`. Quy ước chi tiết: [docs/02-design-bot/formatting-and-notifications.md](docs/02-design-bot/formatting-and-notifications.md).
9. **Giao hàng dễ sao chép.** Nội dung giao (tài khoản/key/token) nằm trong khối code bấm để sao chép, kèm mã đơn và hạn bảo hành; không trộn lẫn với chữ trang trí.
10. **Menu đáy tối giản.** Reply keyboard chỉ giữ bốn lối vào lõi: Mua hàng, Đơn hàng của tôi, Nạp tiền, Bảo hành/Hỗ trợ. Không trùng lặp toàn bộ menu inline.
11. **Hai ngôn ngữ.** Mọi chuỗi hiển thị có bản vi/en; khách chọn khi bắt đầu và đổi được trong cài đặt. Tên sản phẩm/danh mục do shop tự nhập giữ nguyên.
12. **Trạng thái chờ rõ ràng.** Kiểm tra thanh toán, đối soát và giao hàng đều báo đang xử lý rồi cập nhật kết quả trên cùng tin nhắn; lỗi kèm nút thử lại hoặc liên hệ hỗ trợ, không im lặng.

## Không làm

- Không dùng emoji làm hệ thống icon chính cho trạng thái quan trọng (hết hàng, lỗi, thành công phải có chữ rõ ràng).
- Không hiện thông tin kho, số dư hay dữ liệu của shop khác trong bất kỳ màn hình nào.
- Không gửi broadcast không có lối từ chối nhận.
