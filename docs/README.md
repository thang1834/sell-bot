# Tài liệu sell-bot

Bộ tài liệu khởi tạo, trạng thái **docs-only** (chưa có mã ứng dụng). Đọc theo thứ tự dưới đây khi bắt đầu một giai đoạn; catalog tính năng là nguồn duy nhất để tạo issue và GitHub Project.

## 01 — Sản phẩm

- [BRD — yêu cầu nghiệp vụ](01-product/brd.md)
- [Catalog tính năng (44 tính năng, GĐ0–GĐ3)](01-product/feature-catalog.md)
- [User-flow: khách, chủ shop, quản trị nền tảng](01-product/user-flows.md)
- [Chính sách bảo hành và hoàn tiền](01-product/warranty-refund-policy.md)
- [Glossary — thuật ngữ](01-product/glossary.md)

## 02 — Thiết kế bot

- [Màn hình và nút bấm từng luồng](../DESIGN.md) và chi tiết tại [screens-and-buttons.md](02-design-bot/screens-and-buttons.md)
- [Quy ước callback data](02-design-bot/callback-data.md)
- [Định dạng tiền/thời gian và thông báo](02-design-bot/formatting-and-notifications.md)

## 03 — Backend và dữ liệu

- [Kiến trúc multibot](03-backend-data/architecture.md)
- [Mô hình dữ liệu](03-backend-data/data-model.md)
- [Ví và sổ cái](03-backend-data/wallet-and-ledger.md)
- [Kho và giữ hàng chống bán trùng](03-backend-data/stock-and-reservation.md)
- [Thanh toán VCB hybrid và hợp đồng endpoint GAS](03-backend-data/payment-vcb-hybrid.md)
- [Gói dịch vụ và giới hạn shop](03-backend-data/service-plans-and-limits.md)
- [Partner API bán sỉ](03-backend-data/partner-api.md)

## 04 — Bảo mật và quyền riêng tư

- [Bảo mật](04-security-privacy/security.md)
- [Quyền riêng tư, sao lưu và dữ liệu khách](04-security-privacy/privacy-and-backup.md)

## 05 — Chất lượng và quy trình

- [Kế hoạch kiểm thử](05-quality-process/test-plan.md)
- [Quy ước git và CI](05-quality-process/git-and-ci.md)

## 06 — Vận hành và khách hàng

- [Triển khai VPS/Docker](06-operations-customers/deployment.md)
- [Onboarding shop mới](06-operations-customers/shop-onboarding.md)
- [Vận hành kho, hỗ trợ/bảo hành và báo cáo](06-operations-customers/operations-and-support.md)

## ADR — quyết định kiến trúc

- [ADR-0001: Stack Python + aiogram 3 + PostgreSQL](adr/0001-stack.md)
- [ADR-0002: Đa shop (multi-tenant) ngay từ đầu](adr/0002-multi-tenant.md)
- [ADR-0003: Ví và sổ cái thay số dư sửa tay](adr/0003-wallet-ledger.md)
- [ADR-0004: Thanh toán VCB hybrid qua GAS đối soát](adr/0004-vcb-hybrid-payment.md)
- [ADR-0005: Giao hàng từ kho mã hoá, giữ hàng trong transaction](adr/0005-encrypted-stock-delivery.md)
