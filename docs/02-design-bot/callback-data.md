# Quy ước callback data

Callback data của Telegram giới hạn 64 byte; quy ước này giữ payload ngắn, không chứa dữ liệu nhạy cảm và không tin tưởng dữ liệu từ client.

## Định dạng

```text
<action>:<arg1>:<arg2>
```

- `action`: mã ngắn tiếng Anh, ví dụ `cat` (danh mục), `prod` (sản phẩm), `var` (biến thể), `qty`, `buy`, `pay_wallet`, `pay_qr`, `check_pay`, `orders`, `order`, `ticket`, `back`, `home`, `page`.
- Đối số là ID số nguyên hoặc mã trang; không nhúng tên sản phẩm, giá, số dư hay nội dung kho vào callback.
- Ví dụ: `cat:12:1` (danh mục 12, trang 1), `var:345`, `qty:345:2`, `check_pay:987`.

## Quy tắc

1. **Shop suy ra từ bot nhận update**, không lấy `shop_id` từ callback. Mọi ID trong callback phải kiểm tra thuộc shop hiện tại trước khi xử lý; ID của shop khác coi như không tồn tại.
2. **Giá và tồn kho luôn đọc lại từ CSDL** tại thời điểm bấm; không dùng giá client gửi lên. Biến thể đã ẩn/hết hàng trả về thẻ cập nhật kèm thông báo.
3. **Hành động trừ tiền/giao hàng phải idempotent:** bấm hai lần, Telegram gửi lại update, hoặc hai thiết bị cùng bấm chỉ tạo một đơn/một lần trừ ví. Dùng khoá idempotency theo người dùng + ý định mua và trạng thái đơn trong CSDL.
4. **Callback cũ không gây lỗi:** nút trên tin nhắn cũ (sản phẩm đã xoá, đơn đã huỷ) trả lời bằng thông báo ngắn và đưa về màn hình hiện tại, không ném lỗi im lặng.
5. **Phân quyền kiểm tra ở server:** nút quản trị lọt ra ngoài vẫn bị chặn theo vai; ẩn nút không phải là bảo mật.
6. **Phiên bản hoá khi đổi ý nghĩa:** đổi ngữ nghĩa một action thì đổi tên action, tránh nút cũ trên tin nhắn lịch sử hiểu sai.
