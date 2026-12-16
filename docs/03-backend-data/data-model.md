# Mô hình dữ liệu

PostgreSQL là nguồn sự thật. Mọi bảng nghiệp vụ có `shop_id`, `created_at`, `updated_at` (UTC) trừ bảng nền tảng ghi rõ. Tiền: số nguyên đồng. Nội dung nhạy cảm (token, secret, món kho) lưu mã hoá, ghi `*_encrypted`.

## Nền tảng và shop

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `service_plans` | name, limits (jsonb), price, is_active | Gói dịch vụ nền tảng bán cho shop |
| `shops` | name, slug, status (trial/active/locked), plan_id, plan_expires_at | Tenant |
| `shop_bots` | shop_id, telegram_bot_id, username, token_encrypted, is_active | Một shop một bot đang hoạt động |
| `shop_payment_configs` | shop_id, bank_code, account_no, account_name, gas_endpoint, gas_secret_encrypted | Không chứa mật khẩu ngân hàng |
| `shop_members` | shop_id, telegram_user_id, role (owner/staff) | Nhân viên shop |
| `platform_admins` | telegram_user_id | Quản trị nền tảng |

## Khách, ví, sổ cái

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `customers` | shop_id, telegram_user_id, display_name, username, language, is_blocked, referral_code | Duy nhất theo (shop_id, telegram_user_id) |
| `wallets` | shop_id, customer_id, balance_vnd | Số dư cache suy ra từ sổ cái, chỉ service ví được ghi |
| `ledger_entries` | shop_id, wallet_id, amount, balance_after, kind, ref_type, ref_id, idempotency_key | Append-only, không sửa/xoá; duy nhất idempotency_key |

## Danh mục và kho

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `categories` | shop_id, name, sort_order, is_visible | |
| `products` | shop_id, category_id, name, description, image_file_id, is_visible | |
| `variants` | shop_id, product_id, duration_label, duration_days, warranty_kind (none/h24/full/custom), warranty_days, delivery_kind (account/slot/key/credit/token/manual), price, is_visible, max_qty_per_order | Đơn vị bán thật |
| `stock_items` | shop_id, variant_id, content_encrypted, content_hash, status (available/reserved/sold/void), reserved_order_id, reserved_until, sold_order_id, sold_at | `content_hash` chống nhập trùng trong cùng biến thể |

## Đơn, thanh toán, giao hàng

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `orders` | shop_id, customer_id, status (pending_payment/paid/awaiting_delivery/delivered/cancelled/expired/refunded), total, discount, payment_method | |
| `order_items` | shop_id, order_id, variant_id, qty, unit_price, warranty_expires_at | Giá chốt tại thời điểm đặt |
| `deliveries` | shop_id, order_item_id, stock_item_id, delivered_at, replaced_by_delivery_id | Đổi bảo hành tạo delivery mới, không sửa cũ |
| `payment_intents` | shop_id, customer_id, order_id (nullable khi nạp ví), kind (order/topup), code, amount, status (pending/matched/expired/manual_review), expires_at | Mã chuyển khoản duy nhất trong shop và còn hiệu lực |
| `payment_transactions` | shop_id, bank_tx_id, amount, description, transacted_at, matched_intent_id | Duy nhất (shop_id, bank_tx_id) để dedupe đối soát |

## Vận hành

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `warranty_tickets` | shop_id, customer_id, order_id, delivery_id, status, reason, resolution, resolved_at | |
| `promos` | shop_id, code, kind (percent/fixed), value, starts_at, ends_at, max_uses, used_count, variant_scope | |
| `stock_alerts` | shop_id, customer_id, variant_id, notified_at | Nhận tin khi có hàng/pre-order |
| `broadcasts` | shop_id, content, status, scheduled_at, sent_count | Hàng đợi gửi có giới hạn tần suất |
| `referrals` | shop_id, referrer_customer_id, referred_customer_id, commission_ledger_id | Hoa hồng qua sổ cái |
| `audit_logs` | shop_id (nullable cho nền tảng), actor_telegram_id, actor_role, action, target_type, target_id, detail (jsonb) | Không ghi nội dung kho/secret vào detail |

## Ràng buộc quan trọng

- Không bán trùng: chuyển `stock_items` sang reserved/sold bằng cập nhật có điều kiện trong transaction ([stock-and-reservation.md](stock-and-reservation.md)).
- Không cộng ví trùng: `payment_transactions` duy nhất theo mã giao dịch và `ledger_entries.idempotency_key` duy nhất.
- Không lẫn tenant: khoá ngoại và truy vấn luôn kèm `shop_id`; kiểm thử cách ly bắt buộc.


## Bảng GĐ2 (migration 0003)

Mọi bảng nghiệp vụ mới đều có `shop_id` cùng unique/check/index tương ứng:

- `promo_codes`, `promo_redemptions`: mã giảm giá theo shop và lượt dùng gắn đơn (reserved/redeemed/released), chống dùng trùng bằng khoá hàng + conditional update.
- `warranty_tickets`: ticket bảo hành gắn đơn + món đã giao, trạng thái open/replaced/refunded/rejected kèm lý do/số tiền hoàn.
- `stock_alert_subscriptions`: đăng ký nhận tin khi có hàng, chuyển active → notified một lần mỗi đợt nhập.
- `broadcast_campaigns`, `broadcast_deliveries`: chiến dịch broadcast theo shop và kết quả gửi từng khách; `customers.broadcast_opt_out` là lối từ chối nhận.
- `customer_blocks`: danh sách chặn khách theo shop; `variants.max_qty_per_customer` giới hạn mua theo biến thể.
- `manual_reconciliation_cases`: hàng chờ đối soát thủ công, unique theo `(shop_id, bank_tx_id)` chống xử lý trùng.
- Cột bổ sung: `orders.promo_code_id`, `stock_items.void_reason/voided_at`, `deliveries.status` (delivered/replaced/refunded).
