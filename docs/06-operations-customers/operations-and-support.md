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

## Đồng bộ Google Sheets + sao lưu Google Drive

PostgreSQL vẫn là **nguồn sự thật**; Sheets/Drive chỉ là kênh lưu/đồng bộ phụ
để xem số liệu và giữ bản sao ngoài máy chủ. Hệ thống không đọc ngược Sheets
làm dữ liệu chính.

Chuẩn bị một lần (nền tảng): Google Cloud Console tạo project, bật
**Google Sheets API** và **Google Drive API**, rồi chọn một trong hai
đường xác thực:

- **OAuth tài khoản Google của shop (khuyên dùng, bắt buộc nếu muốn sao
  lưu Drive):** file bot tạo/tải lên thuộc tài khoản shop nên dùng quota
  của shop. Các bước:
  1. Google Cloud Console → APIs & Services → Credentials → Create
     credentials → **OAuth client ID** → loại **Desktop app**, lấy
     client ID + client secret. Nếu màn hình OAuth consent còn ở trạng
     thái Testing, thêm email shop vào Test users.
  2. Chạy `python scripts/google_oauth_setup.py --client-id <id>
     --client-secret <secret>`: mở URL consent script in ra, đăng nhập
     tài khoản Google của shop, cho phép; trình duyệt chuyển tới trang
     localhost không tải được — chép nguyên địa chỉ (có `code=...`) dán
     lại vào script. Script đổi code lấy refresh token và in 3 dòng
     `GOOGLE_OAUTH_CLIENT_ID/SECRET/REFRESH_TOKEN` để ghi vào `.env`
     (hoặc thêm `--write-env` để script tự ghi vào `.env` đã gitignore,
     quyền 600). Không commit, không gửi các giá trị này qua chat.
  3. Khởi động lại bot. Đủ cả 3 biến thì bot ưu tiên OAuth; thiếu một
     biến sẽ tự quay về service account.
- **Service account (chỉ đồng bộ Sheets):** tạo service account, khoá
  JSON đặt ngoài git trên máy chủ, trỏ
  `GOOGLE_SERVICE_ACCOUNT_FILE=/đường/dẫn/service-account.json` trong
  `.env`. Service account **không sở hữu dung lượng Drive (quota 0)**:
  nó chỉ ghi được vào spreadsheet/thư mục được **chia sẻ Editor** cho
  email của nó, không tự tạo spreadsheet và tải file sao lưu lên Drive
  sẽ bị `403` quota — muốn backup Drive phải dùng OAuth ở trên (hoặc
  Shared Drive của Google Workspace). Không lưu nội dung khoá JSON vào
  CSDL, không gửi qua chat.

Mỗi shop chọn một trong hai cách gắn sheet/thư mục:

- **Bot tự tạo:** chủ shop gõ `/admin_google_create [email_chủ_shop]` —
  bot tạo spreadsheet `Sell Bot - <tên shop>` + thư mục Drive
  `sell-bot-backup-<slug>`, lưu ID vào cấu hình shop, bật đồng bộ và
  chia sẻ cả hai cho email chủ shop (quyền Editor) nếu có email. Lệnh
  idempotent: đã có thì trả lại link cũ, không tạo trùng; thêm `force`
  ở cuối mới tạo bộ mới. Cách này cần đường OAuth (service account
  quota 0 không tạo được spreadsheet).
- **Tự tạo tay:** tạo spreadsheet + thư mục Drive bằng tài khoản shop;
  nếu dùng service account thì **chia sẻ cả hai cho email service
  account** (quyền Editor), lấy spreadsheet ID và folder ID từ URL, rồi
  cấu hình trong bot:
  `/admin_google_config <spreadsheet_id> <drive_folder_id> [interval_phút] [số bản giữ]`.

Vận hành:

- `/admin_sheet_sync [spreadsheet_id]`: đồng bộ ngay 4 tab **Sản phẩm / Tồn
  kho / Đơn hàng / Ví-Báo cáo** (chỉ số liệu vận hành; không xuất nội dung
  kho, token hay secret). Tab chưa có sẽ được tạo. Trạng thái/lần sync cuối
  lưu trong `shop_google_configs`, có audit; lỗi sync báo rõ mã HTTP và
  không làm hỏng luồng bán.
- Đồng bộ định kỳ: đặt interval theo shop khi cấu hình (hoặc mặc định nền
  tảng `GOOGLE_SYNC_INTERVAL_MINUTES`); worker kiểm tra mỗi vòng đối soát,
  shop nào quá hạn mới sync. Interval 0 = chỉ sync tay.
- `/admin_drive_backup [folder_id]`: xuất JSON shop (không nội dung kho)
  tải lên thư mục Drive, tên `sell-bot-<shop>-<thời gian>.json`, giữ N bản
  gần nhất (`backup_keep`, mặc định `GOOGLE_DRIVE_BACKUP_KEEP=7`), bản cũ
  hơn bị xoá trên Drive. Bản sao lưu CSDL `pg_dump` từ `scripts/backup_db.py`
  có thể tải kèm qua service khi vận hành tự động hoá.
- Lỗi thường gặp: `403` khi đồng bộ = chưa chia sẻ spreadsheet/thư mục
  cho email service account; `403` khi sao lưu Drive bằng service
  account = quota 0, chuyển sang OAuth tài khoản shop; `404` = sai ID;
  chưa cấu hình cả OAuth lẫn `GOOGLE_SERVICE_ACCOUNT_FILE` = nền tảng
  chưa cấu hình khoá Google.
