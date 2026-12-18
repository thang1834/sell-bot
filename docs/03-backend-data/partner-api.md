# Partner API (bán sỉ cho đối tác)

Partner là khách sỉ của **một shop**: có số dư riêng (ví + sổ cái như khách
thường), API key riêng và giá sỉ theo bậc cấu hình theo biến thể. Đơn partner
đi qua cùng luồng đơn/kho/giao hàng với bán lẻ nên chống bán trùng, flash
sale và idempotency dùng chung một cơ chế.

## Xác thực

Mọi endpoint yêu cầu header `X-API-Key`. Key do chủ shop cấp trong bot
(`/admin_partner_key <partner_id>`), chỉ hiện một lần, CSDL chỉ lưu SHA-256
hash. Thu hồi: `/admin_partner_revoke_key <key_id>`. Partner bị khoá
(`/admin_partner_suspend`) nhận `403 account_suspended` ở mọi endpoint.
Giới hạn tần suất mặc định 60 request/phút/key
(`PARTNER_API_RATE_LIMIT_PER_MINUTE`), vượt nhận `429 rate_limited`.

Phản hồi thành công: `{"success": true, "data": ...}`. Lỗi:
`{"success": false, "error": "<mã>", "message": "<mô tả>"}`.

## Endpoint

| Method | Đường dẫn | Mô tả |
|---|---|---|
| GET | `/api/partner/products` | Biến thể bán được: `id`, tên, `price`, mô tả, `category_id`, `stock`, `minimumOrderQuantity`, `wholesale_tiers` |
| GET | `/api/partner/products/{id}` | Chi tiết một biến thể |
| GET | `/api/partner/balance` | `{"balance": ..., "currency": "VND"}` |
| POST | `/api/partner/orders` | Mua hàng, trừ số dư, giao ngay |
| GET | `/api/partner/orders-history?page=1&perPage=20` | Lịch sử đơn (perPage tối đa 100) |
| GET | `/api/partner/orders/{orderId}` | Chi tiết đơn kèm `accounts` đã giao |

`id`/`productId` là **id biến thể** (mỗi biến thể thời hạn × bảo hành là một
mặt hàng bán sỉ riêng).

## Tạo đơn và idempotency

Header `Idempotency-Key` **bắt buộc**, tối đa 150 ký tự (thiếu/quá dài → `422`). Body phải là JSON object; `productId`/`qty` phải là số nguyên dương trong miền lưu trữ. Gửi lại cùng key trả
lại đúng đơn cũ (HTTP 200) mà không trừ tiền/giao hàng lần hai — partner cứ
retry an toàn khi timeout. Đơn mới trả `201`.

```bash
curl --request POST \
  --url 'https://<domain>/api/partner/orders' \
  --header 'X-API-Key: YOUR_API_KEY' \
  --header 'Idempotency-Key: partner-order-20261217-001' \
  --header 'Content-Type: application/json' \
  --data '{"productId": 43, "qty": 10}'
```

```json
{
  "success": true,
  "data": {
    "orderId": 2244,
    "status": "completed",
    "totalAmount": 280000,
    "paymentMethod": "partner_balance",
    "items": [
      {
        "productId": 43,
        "productName": "SLOT CANVA EDU 1 NĂM",
        "quantity": 10,
        "unitPrice": 28000,
        "accounts": ["account|password|2fa...."]
      }
    ]
  }
}
```

Giá áp dụng: bậc sỉ cao nhất mà `qty` đạt được (`/admin_wholesale
<variant_id> <số lượng tối thiểu> <đơn giá>`); flash sale đang chạy chỉ có
thể hạ giá thêm và vẫn trừ suất flash như bán lẻ. `qty` phải đạt
`minimumOrderQuantity` (`/admin_min_qty <variant_id> <số lượng>`, mặc định 1).

## Mã lỗi

| HTTP | Mã | Khi nào |
|---|---|---|
| 401 | `missing_api_key` / `invalid_api_key` | Thiếu/sai/thu hồi key |
| 402 | `insufficient_balance` | Số dư partner không đủ |
| 403 | `account_suspended` | Partner bị shop khoá |
| 404 | `product_not_found` / `order_not_found` | Không có, hoặc đơn của partner khác |
| 409 | `insufficient_stock` | Kho không đủ số lượng |
| 409 | `insufficient_flash_sale_quantity` | Flash sale không còn đủ suất |
| 422 | `missing_idempotency_key`, `invalid_idempotency_key`, `invalid_body`, `invalid_product_id`, `invalid_qty`, `validation_error` | Thiếu/quá dài key chống trùng, body không phải JSON object, sai kiểu, dưới số lượng tối thiểu |
| 429 | `rate_limited` | Vượt giới hạn tần suất |

## Quản trị trong bot (chủ shop)

- `/admin_partner_add <mã> <tên>` — tạo partner; `/admin_partners` — danh sách + số dư
- `/admin_partner_key <partner_id> [tên]` — cấp key (hiện một lần)
- `/admin_partner_revoke_key <key_id>` — thu hồi key
- `/admin_partner_suspend|resume <partner_id>` — khoá/mở partner
- `/admin_partner_adjust <partner_id> <số tiền +/- > [ghi chú]` — cộng/trừ số dư (sổ cái + audit)
- `/admin_wholesale <variant_id> <min_qty> <đơn giá>`, `/admin_wholesale_off <variant_id> <min_qty>`
- `/admin_min_qty <variant_id> <số lượng tối thiểu>`
