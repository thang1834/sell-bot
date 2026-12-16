# Thanh toán VCB hybrid và hợp đồng endpoint GAS

Quyết định: [ADR-0004](../adr/0004-vcb-hybrid-payment.md). Tiền thân là repo `vcb-bot-gas`: QR VietQR, mã chuyển khoản trong nội dung, đăng nhập VCB lấy lịch sử giao dịch và khớp mã + số tiền. sell-bot giữ cơ chế đối soát đó nhưng tách trách nhiệm: **GAS của shop chỉ đối soát, sell-bot giữ đơn/ví/kho và quyết định giao hàng.**

## Luồng

1. sell-bot tạo `payment_intent`: mã chuyển khoản duy nhất, số tiền, hạn thanh toán (mặc định 30 phút), gắn đơn hàng hoặc nạp ví. Đơn mua hàng đồng thời giữ kho ([stock-and-reservation.md](stock-and-reservation.md)).
2. Khách thấy QR VietQR (mã ngân hàng 970436 — Vietcombank, số tài khoản nhận của shop, số tiền, nội dung là mã chuyển khoản) và chuyển khoản.
3. Khách bấm Kiểm tra thanh toán, hoặc worker đối soát định kỳ các intent đang chờ: sell-bot gọi endpoint GAS của shop.
4. GAS đăng nhập VCB bằng thông tin trong Script Properties của shop, lấy lịch sử giao dịch, trả về giao dịch khớp mã (nếu có).
5. sell-bot ghi `payment_transactions` với dedupe theo mã giao dịch ngân hàng; khớp số tiền thì trong **một transaction**: đánh dấu intent đã khớp, cộng ví qua sổ cái (nạp) hoặc xuất kho + giao hàng (mua). GAS trả trùng bao nhiêu lần cũng chỉ xử lý một lần.
6. Không khớp/hết hạn: intent hết hạn, thả giữ hàng. Chuyển khoản sai mã, thiếu hoặc thừa tiền vào hàng chờ đối soát thủ công của shop.

## Hợp đồng endpoint GAS

Yêu cầu từ sell-bot (HTTPS POST, JSON):

```json
{
  "shop_code": "shop-slug",
  "payment_code": "NAPXXXXXX",
  "amount": 160000,
  "created_after": "2026-12-16T11:00:00Z",
  "timestamp": 1765882800,
  "nonce": "random-unique-string",
  "signature": "hex-hmac-sha256"
}
```

- `signature` là HMAC-SHA256 bằng shared secret của shop trên chuỗi chuẩn hoá gồm các trường còn lại; GAS kiểm tra chữ ký, độ lệch `timestamp` (tối đa 5 phút) và `nonce` chưa dùng để chống gọi giả/gọi lại.
- Shared secret lưu mã hoá phía sell-bot và trong Script Properties phía GAS; đổi secret không cần đổi mã chuyển khoản đang chờ nếu hỗ trợ hai secret trong thời gian chuyển đổi.

Phản hồi GAS:

```json
{
  "status": "matched",
  "bank_tx_id": "unique-bank-transaction-id",
  "amount": 160000,
  "description": "NAPXXXXXX",
  "transacted_at": "2026-12-16T11:05:00Z"
}
```

`status` gồm `matched`, `not_found`, `error` (kèm mã lỗi không chứa thông tin nhạy cảm). GAS không trả toàn bộ lịch sử giao dịch, chỉ giao dịch khớp mã được hỏi; không tự giao hàng, không cộng ví, không ghi bảng tính đơn hàng nữa.

## Sửa các điểm yếu của bản tiền thân

| Điểm yếu cũ | Thiết kế sell-bot |
|---|---|
| Chỉ lấy một trang giao dịch gần nhất, dễ sót khi đông khách | GAS trả giao dịch khớp mã cụ thể; sell-bot hỏi lại theo intent đang chờ và đối soát thủ công phần sót, ghi nhận giới hạn này khi vận hành |
| Không lưu mã giao dịch ngân hàng, đối soát trùng giao/cộng hai lần | `payment_transactions` duy nhất theo (shop, mã giao dịch) + idempotency sổ cái |
| Đánh dấu đã giao trước khi giao kho/cộng ví | Một transaction: khớp thanh toán, xuất kho/cộng ví, giao hàng |
| Không giữ hàng khi chờ thanh toán | Reservation có hạn, thả tự động |
| Ví sửa số dư trực tiếp | Sổ cái append-only ([wallet-and-ledger.md](wallet-and-ledger.md)) |
| Kho plaintext trong bảng tính | Kho mã hoá trong PostgreSQL |
| Đăng nhập lại mỗi lần kiểm tra, captcha có thể gãy | Worker gom đối soát theo shop, giãn tần suất, báo lỗi đối soát cho chủ shop/nền tảng thay vì im lặng; port client VCB sau payment adapter ở GĐ3 |

## Ranh giới bí mật

Thông tin đăng nhập ngân hàng chỉ nằm trong Script Properties của từng shop; nền tảng không nhận, không lưu, không hiển thị mật khẩu ngân hàng. Nền tảng chỉ lưu số tài khoản nhận (hiển thị trên QR), endpoint GAS và shared secret mã hoá.

## Client VCB trực tiếp (GĐ3, mặc định tắt)

Client VCB đã được port vào backend sau cùng payment adapter (`payments/vcb_direct.py`): đăng nhập, lấy lịch sử giao dịch có phân trang (vượt giới hạn 20 giao dịch của bản tiền thân), mã hoá request bằng envelope AES-256-GCM + bọc khoá RSA, cache phiên đăng nhập, và fallback về GAS của shop khi lỗi hoặc ngân hàng yêu cầu captcha (không tự giải captcha). Thông tin đăng nhập của từng shop lưu mã hoá AES-GCM trong `shop_vcb_credentials`; chủ shop tự nhập qua lệnh quản trị và nên xoá tin nhắn lệnh sau khi nhập.

Điều kiện bật thật (chưa bật): nền tảng đặt `VCB_DIRECT_ENABLED=true`, shop chọn adapter VCB trực tiếp và nhập thông tin đăng nhập, đồng thời operator xác nhận các hằng số giao thức trong `.env` (`VCB_BASE_URL`, `VCB_PUBLIC_KEY_PEM`, `VCB_STATIC_AUTH`, `VCB_HASH_SALT`, `VCB_BROWSER_ID`) với ngân hàng thật — các hằng số này không chép từ repo tiền thân và chưa được kiểm chứng với ngân hàng thật; kiểm thử chỉ dùng mock HTTP. Thiếu bất kỳ điều kiện nào, hệ thống dùng GAS như cũ.

## Thanh toán bổ sung (GĐ3)

Telegram Stars đã triển khai thật qua invoice aiogram (tiền tệ `XTR`, pre-checkout kiểm tra đơn và số Stars, successful-payment chống trùng charge id, giao hàng cùng luồng đơn thanh toán); shop bật/tắt và đặt tỉ giá VND/Stars trong cấu hình tăng trưởng. Thẻ và crypto chỉ có khung cấu hình tắt mặc định (`card_enabled`, `crypto_enabled`), chưa tích hợp nhà cung cấp: chỉ bật khi có nhu cầu thật, nhà cung cấp được phép vận hành, điều kiện pháp lý/thuế/hoàn tiền rõ ràng và có kiểm thử đối soát riêng — không coi là đã xong.
