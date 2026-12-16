# Màn hình và nút bấm từng luồng

Nguyên tắc chung ở [DESIGN.md](../../DESIGN.md). Mọi màn hình điều hướng sửa tin nhắn tại chỗ; breadcrumb và nút Quay lại/Menu chính có ở màn hình sâu.

## 1. Menu chính của khách

Nội dung: tên shop, lời chào, số dư ví tại shop này. Nút inline hai cột: Mua hàng, Nạp tiền, Đơn hàng của tôi, Bảo hành/Hỗ trợ, Khuyến mãi (nếu shop có), Cài đặt ngôn ngữ. Reply keyboard đáy giữ bốn mục lõi: Mua hàng, Đơn hàng của tôi, Nạp tiền, Bảo hành/Hỗ trợ.

## 2. Danh mục và danh sách sản phẩm

- Danh mục xếp hai cột, kèm số sản phẩm đang bán nếu không gây dài nhãn.
- Danh sách sản phẩm phân trang (mặc định 8 mục/trang), nút Trước/Sau và chỉ số `Trang 2/5`, nút Tìm kiếm và lọc Còn hàng.
- Mỗi dòng sản phẩm chỉ hiện tên và giá từ (giá biến thể rẻ nhất còn hàng); chi tiết nằm ở thẻ sản phẩm.
- Sản phẩm hết toàn bộ biến thể vẫn hiện nhưng ghi Hết hàng và không vào được luồng mua.

## 3. Thẻ sản phẩm và chọn biến thể

Ảnh sản phẩm (nếu có), tên, mô tả, breadcrumb. Biến thể liệt kê hai cột theo thời hạn; chọn biến thể xong thẻ cập nhật: giá, tồn kho, bảo hành (KBH/BH24H/BHF kèm giải thích ngắn), hình thức giao (tự động/giao tay), chính sách đổi/hoàn tóm tắt. Biến thể hết kho hiện Hết hàng và nút Nhận tin khi có hàng thay nút mua.

## 4. Số lượng và xác nhận

Hàng nút số 1–10 (không vượt tồn kho và giới hạn mua), hoặc nhập số lượng bằng tin nhắn. Màn hình xác nhận: sản phẩm, biến thể, số lượng, đơn giá, giảm giá nếu có mã, tổng tiền, số dư ví hiện tại và sau khi trừ (nếu trả bằng ví). Nút: Thanh toán bằng ví (chỉ hiện khi đủ số dư), Chuyển khoản QR, Nhập mã giảm giá, Huỷ.

## 5. Thanh toán chuyển khoản và nạp ví

Ảnh QR VietQR, số tiền, mã chuyển khoản trong khối sao chép, hạn thanh toán đếm ngược theo phút. Nút: Kiểm tra thanh toán, Huỷ đơn (thả giữ hàng). Bấm kiểm tra: tin nhắn chuyển trạng thái Đang đối soát, rồi cập nhật Đã nhận tiền/giao hàng hoặc Chưa thấy giao dịch kèm nút Kiểm tra lại. Không gửi thêm tin nhắn rác cho mỗi lần kiểm tra thất bại.

## 6. Giao hàng và đơn hàng

Tin nhắn giao hàng riêng: mã đơn, sản phẩm/biến thể, từng món trong khối code sao chép, hạn bảo hành, nút Báo lỗi/Bảo hành và Mua thêm. Đơn hàng của tôi: danh sách phân trang theo thời gian giảm dần, trạng thái bằng chữ (Chờ thanh toán, Chờ giao, Đã giao, Đã huỷ, Đang bảo hành), bấm vào xem chi tiết và nội dung đã giao.

## 7. Bảo hành/Hỗ trợ

Từ chi tiết đơn hoặc menu Bảo hành: chọn đơn/món, nhập mô tả lỗi, xác nhận gửi. Danh sách ticket của khách kèm trạng thái (Đang chờ shop, Đã đổi hàng, Đã hoàn ví, Đã từ chối kèm lý do).

## 8. Màn hình chủ shop

Menu quản trị riêng chỉ hiện với vai chủ shop/nhân viên: Doanh thu hôm nay, Đơn chờ giao, Ticket bảo hành, Kho sắp hết, Quản lý danh mục/sản phẩm/biến thể, Nhập kho, Mã giảm giá, Broadcast, Đối soát thủ công, Báo cáo. Thao tác sửa giá/nhập kho theo luồng hội thoại từng bước có xác nhận và huỷ; nhập kho hàng loạt bằng cách gửi nhiều dòng, bot báo số món hợp lệ/trùng/lỗi trước khi lưu.

## 9. Màn hình quản trị nền tảng

Bot nền tảng riêng: danh sách shop, tạo shop, gói dịch vụ/dùng thử/gia hạn, khoá/mở shop, trạng thái kết nối bot/GAS của shop. Không có màn hình xem nội dung kho hay ví khách của shop trong luồng thường.
