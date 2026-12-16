# User-flow

Màn hình và nút bấm tương ứng: [screens-and-buttons.md](../02-design-bot/screens-and-buttons.md).

## 1. Khách hàng

### 1.1 Bắt đầu và chọn ngôn ngữ
`/start` → bot của shop chào, khách mới chọn Tiếng Việt/English → menu chính (Mua hàng, Đơn hàng của tôi, Nạp tiền, Bảo hành/Hỗ trợ). Khách cũ vào thẳng menu chính, ngôn ngữ đã lưu theo shop.

### 1.2 Mua hàng bằng ví
Mua hàng → chọn danh mục (hoặc tìm kiếm) → thẻ sản phẩm → chọn biến thể (thời hạn/bảo hành/hình thức giao) → chọn số lượng → màn hình xác nhận (tổng tiền, số dư sau trừ) → xác nhận → trừ ví + xuất kho trong một transaction → nhận nội dung giao trong khối sao chép kèm mã đơn và hạn bảo hành.

### 1.3 Mua hàng bằng chuyển khoản
Như 1.2 tới bước xác nhận → chọn Chuyển khoản → bot giữ hàng, hiện QR VietQR kèm số tiền và mã chuyển khoản, hạn thanh toán → khách chuyển khoản → bấm Kiểm tra thanh toán (hoặc chờ worker đối soát) → khớp giao dịch → giao hàng như 1.2. Hết hạn giữ hàng mà chưa khớp: đơn hết hạn, hàng được thả, khách tạo đơn mới.

### 1.4 Nạp ví
Nạp tiền → nhập/chọn số tiền → QR VietQR với mã nạp riêng → đối soát khớp → cộng ví qua sổ cái → thông báo số dư mới. Nạp sai mã/thiếu tiền đi vào hàng chờ đối soát thủ công của shop, không tự cộng.

### 1.5 Đơn hàng và bảo hành
Đơn hàng của tôi → danh sách đơn phân trang → chi tiết đơn (biến thể, tiền, trạng thái, nội dung đã giao, hạn bảo hành) → Báo lỗi/Bảo hành → mô tả lỗi → tạo ticket gắn đơn và món hàng → nhận thông báo khi shop xử lý (đổi món mới/hoàn ví/từ chối kèm lý do).

### 1.6 Hết hàng
Biến thể hết kho: nút mua thay bằng Nhận tin khi có hàng (hoặc đặt trước nếu shop bật pre-order) → shop nhập kho mới → bot báo cho khách đã đăng ký.

## 2. Chủ shop / nhân viên shop

### 2.1 Mở shop
Nhận shop từ quản trị nền tảng → gắn token bot của shop, thông tin nhận VietQR, endpoint GAS đối soát + shared secret → kiểm tra kết nối (bot trả lời, GAS đối soát thử) → tạo danh mục/sản phẩm/biến thể đầu tiên → nhập kho → mở bán. Chi tiết: [onboarding shop](../06-operations-customers/shop-onboarding.md).

### 2.2 Vận hành hằng ngày
Nhận thông báo đơn mới/nạp tiền/sắp hết kho → xem báo cáo doanh thu và tồn kho → nhập thêm kho hàng loạt → xử lý ticket bảo hành (đổi/hoàn/từ chối) → đối soát thủ công các giao dịch sai mã → broadcast khuyến mãi khi cần (có giới hạn tần suất và lối từ chối nhận).

### 2.3 Giao tay
Đơn biến thể giao tay thanh toán xong ở trạng thái Chờ giao → chủ shop nhận thông báo → giao nội dung qua bot → khách nhận hàng, đơn chuyển Đã giao.

## 3. Quản trị nền tảng

### 3.1 Quản lý shop và gói
Tạo shop (dùng thử/gói trả phí) → đặt giới hạn theo gói (số sản phẩm, đơn/tháng, broadcast, nhân viên) → theo dõi hết hạn dùng thử/gia hạn → khoá/mở shop khi cần. Shop bị khoá: bot ngừng bán, dữ liệu giữ nguyên để mở lại.

### 3.2 Hỗ trợ shop
Xem trạng thái shop (bot còn sống, GAS đối soát còn trả lời, lỗi gần nhất) mà không xem nội dung kho hay dữ liệu khách chi tiết, trừ khi shop cấp quyền hỗ trợ tạm thời và mọi truy cập đều ghi audit log. Xem [bảo mật](../04-security-privacy/security.md).
