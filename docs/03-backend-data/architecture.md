# Kiến trúc multibot

Stack: [ADR-0001](../adr/0001-stack.md). Đa shop: [ADR-0002](../adr/0002-multi-tenant.md).

## Thành phần

```text
Telegram ──webhook/polling──▶ Bot gateway (aiogram 3, multibot)
                                  │  định tuyến theo bot → shop_id
                                  ▼
                              Handlers (khách / chủ shop / nền tảng)
                                  ▼
                              Services (đơn, ví, kho, bảo hành, promo)
                                  ▼
                    PostgreSQL (nguồn sự thật)   Redis (FSM/cache/rate-limit)
                                  ▲
              Worker đối soát ────┘──▶ GAS của shop (đối soát VCB, ký HMAC)
              Worker nền: hết hạn giữ hàng, nhắc bảo hành, broadcast, báo cáo
```

- **Một tiến trình multibot** phục vụ mọi shop: token từng shop lưu mã hoá trong CSDL, webhook định tuyến theo bot; shop mới mở bán không cần deploy lại. Bot nền tảng là một bot riêng cho quản trị nền tảng.
- **Polling khi dev, webhook production** sau reverse proxy HTTPS; secret webhook kiểm tra mọi update.
- **Service layer giữ nghiệp vụ:** handler Telegram chỉ dịch update thành lời gọi service; quy tắc tiền/kho/tenant nằm ở service và CSDL, test được không cần Telegram.
- **Worker** chạy đối soát định kỳ cho payment intent đang chờ, thả giữ hàng hết hạn, gửi broadcast theo hàng đợi và nhắc ticket quá hạn. Mọi job phải idempotent.

## Cách ly tenant

- `shop_id` suy ra từ bot nhận update (hoặc phiên quản trị nền tảng), không bao giờ từ dữ liệu client gửi.
- Mọi truy vấn nghiệp vụ lọc theo `shop_id`; khoá ngoại kèm ràng buộc cùng shop ở những bảng liên kết chéo (đơn–biến thể–kho–ví).
- Test cách ly tenant là bắt buộc: ID của shop A dùng trong bot shop B phải bị từ chối như không tồn tại ([test plan](../05-quality-process/test-plan.md)).

## Ranh giới thanh toán

Service thanh toán chỉ nói chuyện qua payment adapter; implementation đầu tiên gọi GAS của shop, sau này port client VCB vào backend mà không đổi luồng đơn/ví/kho. Hợp đồng: [payment-vcb-hybrid.md](payment-vcb-hybrid.md).

## Quy ước mã nguồn (khi bắt đầu code)

- Định danh/comment tiếng Anh; chuỗi hiển thị vi/en tách khỏi logic.
- Tiền là số nguyên đồng; thời gian lưu UTC.
- Không truy vấn CSDL trực tiếp trong handler; không sửa số dư ngoài service ví/sổ cái.
- Cấu hình qua biến môi trường, fail-fast khi thiếu hoặc còn giá trị giả (xem `.env.example` ở gốc repo).
