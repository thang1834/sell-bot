# ADR-0002: Đa shop (multi-tenant) ngay từ đầu

Trạng thái: Đã chốt, 2026-12-16.

## Quyết định

Mỗi shop là một tenant độc lập: bot Telegram, danh mục, kho, ví khách, đơn và tài khoản nhận tiền riêng; mọi bảng nghiệp vụ mang shop_id và truy vấn lọc theo shop suy ra từ bot/phiên. Quản trị nền tảng và gói dịch vụ tách khỏi quản trị shop. Một tiến trình multibot phục vụ mọi shop.

## Lý do

Mục tiêu bán nền tảng cho shop khác; thêm shop_id sau khi đã có dữ liệu thật đắt và dễ lẫn dữ liệu. Ví riêng từng shop tránh trách nhiệm số dư chéo giữa các chủ shop độc lập.

## Hệ quả và đánh đổi

Mọi tính năng phải nghĩ theo tenant và có test cách ly; onboarding shop phức tạp hơn bot đơn lẻ. Chấp nhận vì đây là hướng sản phẩm đã chốt.
