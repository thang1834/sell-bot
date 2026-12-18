# Catalog tính năng sell-bot

Nguồn duy nhất để tạo issue và GitHub Project. Đánh số ổn định 1–44, không trùng, không thiếu; tính năng mới thêm số tiếp theo, không đánh số lại. Ưu tiên: P0 bắt buộc cho bản bán được, P1 cần cho vận hành tốt, P2 tăng trưởng. User-flow tương ứng: [user-flows.md](user-flows.md).

## GĐ0 (8 tính năng)

| # | Tính năng | Nhóm | Ưu tiên | Mô tả ngắn |
|---|---|---|---|---|
| 1 | Khung ứng dụng multibot aiogram 3 và cấu hình môi trường | Nền tảng | P0 | Một tiến trình chạy nhiều bot shop, polling khi dev/webhook production, cấu hình fail-fast khi thiếu biến môi trường |
| 2 | CSDL PostgreSQL, migration Alembic và cách ly dữ liệu theo shop_id | Nền tảng | P0 | Mọi bảng nghiệp vụ mang shop_id, truy vấn luôn lọc theo shop, migration có kiểm soát |
| 3 | Redis cho trạng thái hội thoại, cache và giới hạn tần suất | Nền tảng | P0 | FSM của aiogram, cache danh mục/tồn kho ngắn hạn, rate-limit chống spam |
| 4 | Đăng ký người dùng Telegram theo shop và chọn ngôn ngữ Việt/Anh | Người dùng | P0 | Khách mới chọn ngôn ngữ, hồ sơ tách riêng từng shop |
| 5 | Phân quyền ba vai quản trị nền tảng/chủ shop/khách và audit log nền | Bảo mật | P0 | Kiểm tra quyền ở mọi handler, ghi nhật ký hành động quản trị |
| 6 | Mã hoá bí mật khi lưu: token bot, shared secret GAS và nội dung kho | Bảo mật | P0 | Mã hoá đối xứng bằng khoá chính ngoài CSDL, không lưu plaintext |
| 7 | Docker Compose, healthcheck, logging và khung CI/kiểm thử | Vận hành | P0 | Chạy lặp lại được trên VPS, CI chạy test và kiểm tra định dạng |
| 8 | Payment adapter và hợp đồng endpoint GAS đối soát ký HMAC | Thanh toán | P0 | Interface thanh toán thống nhất, mock GAS để test không cần ngân hàng thật |

## GĐ1 (16 tính năng)

| # | Tính năng | Nhóm | Ưu tiên | Mô tả ngắn |
|---|---|---|---|---|
| 9 | Quản trị nền tảng: tạo/khoá shop, gói dịch vụ, dùng thử và gia hạn | Nền tảng | P0 | Tách khỏi quản trị shop, giới hạn theo gói áp dụng thật |
| 10 | Onboarding shop: gắn token bot, thông tin VietQR và endpoint GAS đối soát | Shop | P0 | Kiểm tra kết nối bot/GAS trước khi mở bán, hướng dẫn từng bước |
| 11 | Danh mục sản phẩm theo shop với thứ tự hiển thị tuỳ chỉnh | Danh mục | P0 | Thêm/sửa/ẩn danh mục, sắp xếp thứ tự |
| 12 | Sản phẩm và biến thể theo thời hạn, bảo hành và hình thức giao | Danh mục | P0 | Giá/tồn/bảo hành gắn ở biến thể KBH/BH24H/BHF, tài khoản/slot/key/credit/token |
| 13 | Kho hàng số nhập hàng loạt, mã hoá và kiểm tra trùng lặp | Kho | P0 | Nhập nhiều món một lần, phát hiện món trùng, xem tồn theo biến thể |
| 14 | Thẻ sản phẩm, tồn kho trực tiếp, tìm kiếm, lọc và phân trang | Mua hàng | P0 | Ảnh/giá/tồn/bảo hành rõ ràng, nút hai cột, breadcrumb |
| 15 | Chọn số lượng, mua một chạm và màn hình xác nhận trước khi trừ tiền | Mua hàng | P0 | Xác nhận ghi rõ tổng tiền và số dư sau trừ |
| 16 | Giữ hàng chống bán trùng và tự thả khi hết hạn thanh toán | Kho | P0 | Reserve trong transaction, món cuối cùng chỉ một đơn giữ được |
| 17 | Ví khách riêng từng shop và sổ cái mọi biến động số dư | Ví | P0 | Không sửa số dư tay, tra soát được từng bút toán |
| 18 | Nạp ví bằng QR VietQR với mã chuyển khoản duy nhất | Thanh toán | P0 | QR đúng số tiền/nội dung, hạn thanh toán rõ ràng |
| 19 | Đối soát VCB qua GAS của shop, chống xử lý trùng giao dịch ngân hàng | Thanh toán | P0 | Ký HMAC, dedupe theo mã giao dịch, khớp mã và số tiền |
| 20 | Thanh toán đơn bằng số dư ví hoặc chuyển khoản trực tiếp | Thanh toán | P0 | Hai đường thanh toán cùng một luồng đơn/giao hàng |
| 21 | Giao hàng tự động từ kho kèm biên nhận và hạn bảo hành | Giao hàng | P0 | Nội dung trong khối sao chép, gắn mã đơn |
| 22 | Biến thể giao tay với hàng chờ và xác nhận giao của chủ shop | Giao hàng | P1 | Đơn chờ giao, chủ shop giao qua bot, khách nhận thông báo |
| 23 | Đơn hàng của tôi: danh sách, chi tiết và trạng thái đơn | Đơn hàng | P0 | Xem lại nội dung đã giao và hạn bảo hành |
| 24 | Thông báo chủ shop: đơn mới, nạp tiền và sắp hết kho | Shop | P1 | Ngưỡng tồn thấp cấu hình được |

## GĐ2 (12 tính năng)

| # | Tính năng | Nhóm | Ưu tiên | Mô tả ngắn |
|---|---|---|---|---|
| 25 | Quản trị trong bot: danh mục, sản phẩm, biến thể và giá | Shop | P0 | CRUD không cần bảng tính, kiểm tra quyền chủ shop |
| 26 | Quản trị kho: nhập thêm, xem tồn, huỷ món lỗi và cảnh báo tồn thấp | Kho | P0 | Món đã giao không sửa được, huỷ món chưa bán có audit |
| 27 | Báo lỗi và bảo hành bằng ticket gắn đơn và món hàng | Bảo hành | P0 | Khách tạo ticket, shop đổi/hoàn/từ chối kèm lý do |
| 28 | Đổi hàng và hoàn tiền vào ví theo chính sách bảo hành | Bảo hành | P0 | Bút toán sổ cái/bản ghi giao mới, không sửa lịch sử đơn |
| 29 | Mã giảm giá theo shop với điều kiện và giới hạn lượt dùng | Khuyến mãi | P1 | Giảm theo phần trăm/số tiền, hạn dùng, áp cho biến thể chọn lọc |
| 30 | Đặt trước và đăng ký nhận tin khi biến thể có hàng trở lại | Mua hàng | P1 | Báo khách khi nhập kho mới, tránh spam |
| 31 | Broadcast thông báo tới khách của shop có giới hạn tần suất | Shop | P1 | Có lối từ chối nhận, giới hạn theo gói dịch vụ |
| 32 | Báo cáo doanh thu, đơn hàng, tồn kho và nạp ví theo thời gian | Báo cáo | P1 | Số liệu theo shop, xuất được để đối chiếu |
| 33 | Chống spam, chặn khách gây rối và giới hạn mua theo biến thể | Bảo mật | P1 | Rate-limit hành động nhạy cảm, danh sách chặn theo shop |
| 34 | Đối soát thủ công cho chuyển khoản sai mã, thiếu hoặc thừa tiền | Thanh toán | P0 | Hàng chờ xử lý, cộng ví/hoàn có ghi nhận và audit |
| 35 | Sao lưu, khôi phục và xuất dữ liệu của từng shop | Vận hành | P1 | Backup định kỳ, khôi phục kiểm chứng, xuất dữ liệu khi shop rời nền tảng |
| 36 | Audit log đầy đủ và tra cứu giao dịch ví/đơn cho chủ shop và nền tảng | Bảo mật | P1 | Ai làm gì lúc nào, không xem nội dung kho của shop khác |

## GĐ3 (8 tính năng)

| # | Tính năng | Nhóm | Ưu tiên | Mô tả ngắn |
|---|---|---|---|---|
| 37 | Giới thiệu bạn bè và hoa hồng vào ví theo chính sách shop | Tăng trưởng | P1 | Mã giới thiệu theo shop, chống tự giới thiệu |
| 38 | Hạng khách hàng thân thiết và ưu đãi theo hạng | Tăng trưởng | P2 | Hạng theo tổng chi tiêu tại shop |
| 39 | Flash sale theo khung giờ với giới hạn số suất | Khuyến mãi | P2 | Giá sale tự hết hạn, không bán vượt suất |
| 40 | Mini App cửa hàng trong Telegram | Mua hàng | P2 | Trải nghiệm web trong Telegram dùng chung backend/đơn/ví |
| 41 | API và webhook công khai cho shop tích hợp hệ ngoài | Tích hợp | P2 | Khoá API theo shop, ký webhook, giới hạn tần suất |
| 42 | Port client VCB vào backend sau payment adapter | Thanh toán | P1 | Bỏ phụ thuộc GAS khi đủ điều kiện kho bí mật theo shop |
| 43 | Thanh toán bổ sung Telegram Stars, thẻ hoặc crypto theo nhu cầu thật | Thanh toán | P2 | Chỉ làm khi có nhu cầu và điều kiện pháp lý/vận hành rõ |
| 44 | Thống kê nâng cao và dự báo nhu cầu nhập kho | Báo cáo | P2 | Xu hướng bán theo biến thể, gợi ý nhập hàng |

## Bổ sung sau GĐ3

| # | Tính năng | Nhóm | Ưu tiên | Mô tả ngắn |
|---|---|---|---|---|
| 45 | Partner API bán sỉ: số dư partner, giá sỉ theo bậc, mua qua API chống trùng | Tích hợp | P1 | X-API-Key theo partner, Idempotency-Key bắt buộc, min-qty theo biến thể |
| 46 | Đồng bộ Google Sheets + sao lưu Google Drive theo shop | Vận hành | P2 | Service account, PostgreSQL vẫn là nguồn sự thật |
| 47 | i18n triệt để vi/en cho bot, thông báo và Mini App | Trải nghiệm | P1 | Không còn chuỗi hiển thị hard-code ngoài hệ i18n |

## Quy ước tạo issue/Project

- Mỗi tính năng là một issue riêng, tiêu đề mô tả đầy đủ kèm số thứ tự, ví dụ `18 · Đối soát VCB qua GAS của shop, chống xử lý trùng giao dịch ngân hàng`.
- Project có view Tính năng (toàn bộ 47 mục từ đầu), Giai đoạn, Lệnh & màn hình, Bug; cột Nhóm/Giai đoạn/Ưu tiên/Status dùng badge màu.
- Tính năng chỉ đóng khi có kiểm thử tương ứng trong [kế hoạch kiểm thử](../05-quality-process/test-plan.md) và tài liệu liên quan đã cập nhật.

## Trạng thái triển khai

GĐ0–GĐ3 (1–44) đã triển khai trong mã nguồn và có kiểm thử tự động (migration 0001–0004), chưa deploy production. Riêng 42 (VCB trực tiếp) mặc định tắt chờ operator xác nhận hằng số giao thức và shop chọn adapter; 43 đã làm Telegram Stars, thẻ/crypto chỉ có cấu hình tắt mặc định chờ nhu cầu và điều kiện pháp lý/vận hành; 40 Mini App cần domain HTTPS công khai khi deploy. Chi tiết ở README và CHANGELOG.
