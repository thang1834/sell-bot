# Changelog

Mọi thay đổi đáng kể của dự án ghi tại đây, mới nhất ở trên. Định dạng theo Keep a Changelog rút gọn; dự án chưa phát hành bản nào nên chưa có số phiên bản.

## Chưa phát hành

### Thêm mới

- 2026-12-16: GĐ0 tính năng 1–8: khung multibot aiogram 3 (polling/webhook, token shop giải mã từ CSDL), PostgreSQL + SQLAlchemy async + Alembic migration đầu tiên (shops, shop_bots, customers, shop_members, platform_admins, audit_logs, service_plans, shop_subscriptions, shop_payment_configs), Redis FSM/cache/rate-limit, đăng ký người dùng theo shop + ngôn ngữ vi/en, phân quyền 3 vai + audit log, mã hoá AES-GCM cho token/secret/kho, Docker Compose + CI (pytest/ruff/link/migration trên PostgreSQL), payment adapter GAS ký HMAC-SHA256 kèm mock chống replay. Chưa deploy production.

- 2026-12-16: Bộ tài liệu khởi tạo (docs-only): BRD, catalog 44 tính năng GĐ0–GĐ3, user-flow, chính sách bảo hành/hoàn tiền, thiết kế màn hình bot, kiến trúc multibot, mô hình dữ liệu đa shop, ví + sổ cái, kho + giữ hàng chống bán trùng, thanh toán VCB hybrid qua GAS ký HMAC, bảo mật/quyền riêng tư, kế hoạch kiểm thử, vận hành/onboarding shop và ADR-0001 đến ADR-0005.
- 2026-12-16: Tạo repo `thang1834/sell-bot` (Private, nhánh `main`).
