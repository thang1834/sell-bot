# Vận hành kho, hỗ trợ/bảo hành và báo cáo

## Vận hành kho

- Nhập kho hàng loạt theo biến thể, kiểm tra trùng trước khi lưu; tồn thấp chạm ngưỡng thì bot nhắc chủ shop.
- Món lỗi chưa bán: huỷ (void) có audit; món đã bán không sửa lịch sử.
- Kiểm kê định kỳ: đối chiếu tồn khả dụng + đang giữ + đã bán với số món đã nhập; chênh lệch phải có bản ghi giải thích.

## Hỗ trợ và bảo hành

- Ticket bảo hành xử lý theo [chính sách](../01-product/warranty-refund-policy.md): đổi món, hoàn ví hoặc từ chối kèm lý do; mọi xử lý ghi audit và thông báo khách.
- Ticket quá hạn phản hồi cam kết: hệ thống nhắc chủ shop; nền tảng chỉ can thiệp khi shop không phản hồi kéo dài theo điều khoản gói dịch vụ.
- Đối soát thủ công (sai mã/thiếu/thừa tiền) xử lý trong hàng chờ riêng, cộng ví/hoàn có bút toán và lý do.

## Báo cáo

- Chủ shop: doanh thu, số đơn, nạp ví, hoàn bảo hành, tồn kho theo biến thể, sản phẩm bán chạy — theo ngày/tháng, chỉ số liệu shop mình.
- Nền tảng: số shop hoạt động, dùng thử sắp hết hạn, lỗi đối soát theo shop, mức dùng giới hạn gói — không báo cáo nội dung kho hay chi tiết khách của shop.
- Số liệu tiền đối chiếu được với sổ cái và giao dịch ngân hàng đã khớp; báo cáo không sửa được số gốc.


## Sao lưu, khôi phục và xuất dữ liệu shop (GĐ2)

- `scripts/backup_db.py --output-dir <thư mục> --keep 14`: sao lưu toàn bộ PostgreSQL bằng `pg_dump --format=custom`, tự xoá bản cũ vượt số giữ. Master key mã hoá **không** nằm trong bản sao lưu và phải lưu riêng; mất master key thì token/secret/nội dung kho trong bản sao lưu không giải mã được.
- `scripts/restore_db.py <file.dump>`: mặc định chỉ kiểm chứng bằng `pg_restore --list`. Khôi phục thật cần thêm `--restore` và biến môi trường `RESTORE_CONFIRM=yes`; nên khôi phục vào CSDL scratch trước, kiểm tra giải mã mẫu, rồi mới khôi phục production.
- `scripts/export_shop.py --shop-id <id> --output <file.json>`: xuất dữ liệu một shop (danh mục/sản phẩm/biến thể/khách/ví/sổ cái/đơn/ticket/metadata kho) dạng JSON; không xuất token bot hay shared secret GAS. Chỉ thêm `--with-stock` khi chủ shop yêu cầu rõ mới kèm nội dung kho đã giải mã. Trong bot: `/admin_export` và `/admin_export_stock` (chủ shop, có audit).
- Đối soát thủ công: `/admin_recon` xem hàng chờ, `/admin_recon_add <bank_tx_id> <số tiền> [mã thanh toán] [ghi chú]` nhập giao dịch sai mã/thiếu/thừa, rồi cộng ví/gán đơn/hoàn/từ chối; mỗi mã giao dịch ngân hàng chỉ xử lý một lần.
