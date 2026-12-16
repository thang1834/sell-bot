# Changelog

Mọi thay đổi đáng kể của dự án ghi tại đây, mới nhất ở trên. Định dạng theo Keep a Changelog rút gọn; dự án chưa phát hành bản nào nên chưa có số phiên bản.

## Chưa phát hành

### Thêm mới

- 2026-12-16: GĐ2 tính năng 25–36: quản trị catalog/kho trong bot (chủ shop, audit, huỷ món lỗi chưa bán, tồn thấp), ticket bảo hành gắn đơn/món hàng với đổi hàng/hoàn ví (BHF prorata, KBH từ chối có lý do), mã giảm giá phần trăm/số tiền giới hạn tổng/theo khách/biến thể chống dùng trùng đồng thời, đăng ký nhận tin khi có hàng (một lần mỗi đợt nhập), broadcast giới hạn gói/opt-out/báo cáo gửi/cách ly shop, báo cáo doanh thu/đơn/tồn/nạp + CSV cho chủ shop và nền tảng, chặn khách/giới hạn mua theo biến thể/rate-limit nhạy cảm, đối soát thủ công sai mã/thiếu/thừa chống trùng giao dịch ngân hàng, script backup pg_dump/restore kiểm chứng/export JSON từng shop (không kèm secret; nội dung kho chỉ khi chủ shop yêu cầu rõ), audit log + tra cứu ví/đơn. Migration 0003 (promo, ticket, stock alert, broadcast, block, đối soát thủ công). Sửa lỗi CI GĐ1: `ModuleNotFoundError: No module named 'tests'` bằng `tests/__init__.py` + cấu hình pytest `pythonpath`. Chưa deploy production, chưa kiểm chứng Telegram/PostgreSQL/Redis/GAS/pg_dump thật.

- 2026-12-16: GĐ1 tính năng 9–24: quản trị nền tảng (gói dịch vụ cơ chế cấu hình giới hạn, tạo/khoá shop, dùng thử/gia hạn), onboarding shop (token bot mã hoá/kiểm tra getMe, VietQR, endpoint GAS + kiểm tra HMAC, chỉ mở bán khi đủ điều kiện), danh mục/sản phẩm/biến thể KBH/BH24H/BHF, kho nhập hàng loạt mã hoá chống trùng, duyệt hàng tìm kiếm/lọc/phân trang 8/trang, giữ hàng 15 phút chống bán trùng, ví riêng từng shop + sổ cái append-only, nạp QR hạn 30 phút, đối soát VCB qua GAS dedupe mã giao dịch ngân hàng + worker, mua bằng ví/chuyển khoản, giao tự động kèm hạn bảo hành, giao tay, đơn hàng của tôi, thông báo chủ shop. Migration 0002. Chưa deploy production, chưa kiểm chứng Telegram/PostgreSQL/GAS thật.

- 2026-12-16: GĐ0 tính năng 1–8: khung multibot aiogram 3 (polling/webhook, token shop giải mã từ CSDL), PostgreSQL + SQLAlchemy async + Alembic migration đầu tiên (shops, shop_bots, customers, shop_members, platform_admins, audit_logs, service_plans, shop_subscriptions, shop_payment_configs), Redis FSM/cache/rate-limit, đăng ký người dùng theo shop + ngôn ngữ vi/en, phân quyền 3 vai + audit log, mã hoá AES-GCM cho token/secret/kho, Docker Compose + CI (pytest/ruff/link/migration trên PostgreSQL), payment adapter GAS ký HMAC-SHA256 kèm mock chống replay. Chưa deploy production.

- 2026-12-16: Bộ tài liệu khởi tạo (docs-only): BRD, catalog 44 tính năng GĐ0–GĐ3, user-flow, chính sách bảo hành/hoàn tiền, thiết kế màn hình bot, kiến trúc multibot, mô hình dữ liệu đa shop, ví + sổ cái, kho + giữ hàng chống bán trùng, thanh toán VCB hybrid qua GAS ký HMAC, bảo mật/quyền riêng tư, kế hoạch kiểm thử, vận hành/onboarding shop và ADR-0001 đến ADR-0005.
- 2026-12-16: Tạo repo `thang1834/sell-bot` (Private, nhánh `main`).
