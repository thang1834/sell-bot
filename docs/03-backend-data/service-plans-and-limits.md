# Gói dịch vụ và giới hạn shop

Nền tảng bán gói dịch vụ cho shop; giá và con số giới hạn cụ thể do kinh doanh cấu hình trong dữ liệu gói, không hard-code trong mã nguồn. Tài liệu này định nghĩa cơ chế.

## Gói gồm gì

- Thời hạn: dùng thử (trial) và các gói trả phí theo tháng/năm; hết hạn có thời gian ân hạn trước khi khoá bán.
- Giới hạn quy mô: số danh mục/sản phẩm/biến thể đang hiển thị, số món kho, số nhân viên shop.
- Giới hạn vận hành: số đơn mỗi tháng, số lượt broadcast mỗi tháng, tần suất đối soát tự động.
- Tính năng theo gói: promo, referral, Mini App, API/webhook có thể chỉ mở ở gói cao hơn.

## Nguyên tắc áp giới hạn

1. Vượt giới hạn thì **chặn tạo mới** (sản phẩm/broadcast/nhân viên) và báo rõ cho chủ shop; không xoá dữ liệu, không chặn khách xem đơn cũ hay ticket bảo hành đang mở.
2. Hết hạn gói: bot ngừng nhận đơn/nạp mới sau ân hạn, dữ liệu giữ nguyên để gia hạn mở lại; khách vẫn xem được đơn và nội dung đã mua.
3. Đổi gói áp dụng ngay cho giới hạn cao hơn; hạ gói áp dụng từ kỳ sau hoặc khi shop tự giảm xuống dưới giới hạn mới.
4. Mọi thay đổi gói/khoá/mở shop ghi audit log và thông báo cho chủ shop trước khi có hiệu lực, trừ khoá khẩn cấp vì vi phạm.

## Quản trị nền tảng

Tạo shop, gán gói/dùng thử, gia hạn, khoá/mở và xem trạng thái kết nối thuộc vai quản trị nền tảng, tách khỏi quản trị shop ([BRD](../01-product/brd.md)). Thu phí gói dịch vụ của shop là quy trình kinh doanh riêng, không trộn với ví khách của shop.

## Gói gợi ý (seed sẵn, sửa được)

Giá dưới đây là **gợi ý khởi điểm** cho shop bán hàng số tại Việt Nam, seed bằng
`/platform_seed_plans` trong bot hoặc `scripts/seed_plans.py` (idempotent, không
ghi đè gói đã sửa). Giá/giới hạn/tính năng lưu trong dữ liệu gói, sửa bất cứ lúc
nào bằng `/platform_plan_edit`; logic bán hàng không hard-code các con số này.
Muốn bán một giá full options thì chỉ dùng gói Business.

| | Trial | Starter | Pro | Business |
|---|---|---|---|---|
| Giá/tháng | 0đ (dùng thử) | 99.000đ | 249.000đ | 599.000đ |
| Danh mục / sản phẩm / biến thể | 5 / 20 / 60 | 10 / 100 / 300 | 50 / 1.000 / 5.000 | không giới hạn |
| Món kho | 500 | 5.000 | 100.000 | không giới hạn |
| Đơn/tháng | 100 | 1.000 | 10.000 | không giới hạn |
| Broadcast/tháng (người nhận/lần) | 2 (200) | 4 (1.000) | 20 (10.000) | không giới hạn |
| Partner bán sỉ | — | 3 | 50 | không giới hạn |
| Nhân viên shop | 1 | 2 | 10 | không giới hạn |
| Tính năng cốt lõi | bán hàng, ví, VietQR/GAS, promo, flash sale, referral, loyalty, Mini App, Sheets | + Partner API, API/webhook, Drive backup, Stars | + VCB trực tiếp | full options + ưu tiên hỗ trợ |

Cờ tính năng trong `limits.features`: `promo`, `flash_sale`, `referral`,
`loyalty`, `mini_app`, `public_api`, `webhook`, `partner_api`,
`google_sheets`, `google_drive_backup`, `vcb_direct`, `stars`, `broadcast`.
Thiếu cờ nghĩa là bật; đặt `false` để tắt theo gói. Giới hạn số dùng khoá
`max_categories`, `max_products`, `max_variants`, `max_stock_items`,
`max_orders_per_month`, `max_broadcasts_per_month`,
`max_broadcast_recipients`, `max_partners`, `max_staff`; thiếu khoá nghĩa là
không giới hạn. Vượt giới hạn/ tính năng ngoài gói bị chặn tạo mới kèm lỗi rõ
mã `plan_limit`/`plan_feature`, không xoá dữ liệu cũ.

## Lệnh quản lý gói và toàn diện

Platform admin (bot nền tảng): `/platform_plans`, `/platform_seed_plans`,
`/platform_plan_edit <id> price|limit|feature|active ...`,
`/platform_create_plan`, `/platform_shops`, `/platform_create_shop`,
`/platform_assign_plan <shop> <plan> <days>` (gán/gia hạn),
`/platform_shops_by_plan <plan>`, `/platform_expiring [days]`,
`/platform_shop_detail <shop>`, `/platform_lock_shop`/`unlock`,
`/platform_report`, `/platform_audit`, `/onboard_bot`, `/onboard_payment`,
`/shop_open`, `/shop_status`.

Chủ shop (bot shop): catalog/kho (`/admin_categories`, `/admin_products`,
`/admin_add_*`, `/admin_edit_*`, `/admin_import_stock`, `/admin_stock`,
`/admin_stock_detail`, `/admin_void_stock`), bán hàng (`/admin_promo_*`,
`/admin_flash`, `/admin_growth`, `/admin_queue`, `/admin_tickets`,
`/admin_ticket_*`, `/admin_recon*`), khách/partner (`/admin_customers`,
`/admin_block*`, `/admin_partner*`, `/admin_wholesale*`, `/admin_min_qty`,
`/admin_broadcast`), thành viên (`/admin_members`, `/admin_member_add`,
`/admin_member_remove`), cấu hình (`/admin_shop_config`, `/admin_api_key`,
`/admin_api_keys`, `/admin_api_key_revoke`, `/admin_webhook`,
`/admin_webhooks`, `/admin_webhook_off`, `/admin_google_config`,
`/admin_google_create`, `/admin_sheet_sync`, `/admin_drive_backup`, `/admin_vcb_direct`), báo cáo
(`/admin_report`, `/admin_orders_csv`, `/admin_forecast`, `/admin_lookup`,
`/admin_audit`, `/admin_export`, `/admin_export_stock`). Màn hình cấu hình
chỉ báo đã/chưa cấu hình, không hiện token/secret.
