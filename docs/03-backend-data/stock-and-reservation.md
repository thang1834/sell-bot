# Kho và giữ hàng chống bán trùng

Quyết định: [ADR-0005](../adr/0005-encrypted-stock-delivery.md).

## Vòng đời món kho

```text
available ──giữ cho đơn chờ thanh toán──▶ reserved ──thanh toán khớp──▶ sold
    ▲                                        │
    └──────── hết hạn giữ / huỷ đơn ─────────┘
available ──chủ shop huỷ món lỗi──▶ void
```

- Nội dung món (tài khoản/key/token) lưu mã hoá; bản rõ chỉ giải mã tại thời điểm giao cho đúng khách và khi chủ shop xem món chưa bán có audit.
- Nhập hàng loạt kiểm tra trùng bằng `content_hash` trong cùng biến thể; báo số món nhận/trùng/lỗi trước khi lưu.
- Món đã bán không sửa, không bán lại; đổi bảo hành lấy món mới từ kho, món cũ giữ nguyên lịch sử.

## Giữ hàng (reservation)

1. Tạo đơn chờ chuyển khoản: trong một transaction, chọn đủ số món `available` của biến thể và chuyển sang `reserved` kèm `reserved_order_id`, `reserved_until` (mặc định 15 phút, cấu hình được). Không đủ món thì không tạo đơn.
2. Cập nhật có điều kiện trạng thái (`WHERE status='available'`) hoặc khoá dòng `FOR UPDATE SKIP LOCKED` để hai đơn đồng thời không giữ cùng một món cuối.
3. Thanh toán khớp trong hạn: món chuyển `sold`, tạo delivery, đơn `delivered` — cùng transaction với ghi nhận giao dịch ngân hàng.
4. Hết hạn/huỷ: worker thả món về `available`, đơn `expired/cancelled`. Khách chuyển khoản sau khi hết hạn đi vào đối soát thủ công, không tự giao món đã thả cho người khác.
5. Mua bằng ví không cần giữ hàng trung gian: trừ ví + xuất kho trong một transaction; hết kho tại thời điểm trừ thì rollback toàn bộ.

## Biến thể giao tay

Không có món kho; đơn thanh toán xong ở `awaiting_delivery`, chủ shop giao nội dung qua bot, hệ thống lưu delivery và chuyển `delivered`. Quá hạn giao cam kết thì nhắc chủ shop; khách được huỷ hoàn ví theo [chính sách](../01-product/warranty-refund-policy.md).
