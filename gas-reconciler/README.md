# GAS đối soát VCB cho từng shop

Apps Script này là **dịch vụ đối soát của một shop**: sell-bot hỏi "mã chuyển
khoản này đã vào tài khoản chưa?", script đăng nhập Vietcombank bằng thông
tin trong Script Properties của shop, quét lịch sử giao dịch và trả về đúng
giao dịch khớp mã. Script **không** giao hàng, **không** cộng ví, **không**
trả toàn bộ lịch sử — sell-bot quyết định mọi thứ còn lại và chống xử lý
trùng theo mã giao dịch ngân hàng. Hợp đồng đầy đủ:
[docs/03-backend-data/payment-vcb-hybrid.md](../docs/03-backend-data/payment-vcb-hybrid.md).

Mỗi shop triển khai **một bản riêng trong tài khoản Google của shop**. Nền
tảng không giữ mật khẩu ngân hàng của shop.

## Cài đặt từng bước

1. Vào [script.google.com](https://script.google.com) bằng tài khoản Google
   của shop → **New project**, đặt tên ví dụ `sell-bot-reconciler-<shop>`.
2. Xoá nội dung mặc định của `Code.gs`, dán toàn bộ file
   [`Code.gs`](Code.gs) trong thư mục này vào, lưu lại.
3. **Project Settings → Script Properties → Add script property**, thêm:

   | Property | Giá trị |
   |---|---|
   | `SHARED_SECRET` | Chuỗi ngẫu nhiên dài (ví dụ `openssl rand -hex 32`); cùng giá trị sẽ nhập vào onboarding sell-bot |
   | `SHOP_CODE` | Slug của shop trong sell-bot, ví dụ `trial-shop` |
   | `VCB_USER` | Tên đăng nhập Vietcombank của shop |
   | `VCB_PASS` | Mật khẩu Vietcombank của shop |
   | `VCB_ACC` | Số tài khoản nhận chuyển khoản (trùng số trên QR VietQR) |
   | `VCB_BASE_URL` | URL gốc API ngân hàng, không có `/` cuối |
   | `VCB_PUBLIC_KEY_PEM` | Khoá công khai RSA của ngân hàng, dạng PEM |
   | `VCB_STATIC_AUTH` | (tuỳ chọn) hằng số xác thực tĩnh của giao thức |
   | `VCB_HASH_SALT` | (tuỳ chọn) muối băm định danh đăng nhập |
   | `VCB_BROWSER_ID` | (tuỳ chọn) định danh trình duyệt đã đăng ký |

   Các hằng số giao thức (`VCB_BASE_URL`, `VCB_PUBLIC_KEY_PEM`,
   `VCB_STATIC_AUTH`, `VCB_HASH_SALT`, `VCB_BROWSER_ID`) lấy từ bản triển
   khai đối soát đang chạy của shop/operator xác nhận với ngân hàng thật —
   **không có giá trị thật nào trong repo này** và không chép từ repo cũ
   vào code. Thiếu hằng số bắt buộc, endpoint trả `not_configured`.
4. **Deploy → New deployment → Web app**:
   - Execute as: **Me** (tài khoản Google của shop).
   - Who has access: **Anyone** (sell-bot gọi không kèm đăng nhập Google;
     bảo vệ nằm ở chữ ký HMAC + nonce, không nằm ở quyền truy cập Web App).
   - Deploy, cấp quyền khi Google hỏi (UrlFetch + Cache), copy **Web app
     URL** dạng `https://script.google.com/macros/s/.../exec` — đây là
     endpoint nhập vào onboarding sell-bot cùng `SHARED_SECRET`.
5. Kiểm tra bằng yêu cầu thử ký HMAC (mã thanh toán giả, kỳ vọng
   `not_found` hoặc `error` kèm mã rõ ràng):

   ```bash
   GAS_ENDPOINT='https://script.google.com/macros/s/.../exec' \
   SHARED_SECRET='...' SHOP_CODE='trial-shop' \
   python3 gas-reconciler/test-request.py
   ```

6. Mở endpoint bằng trình duyệt (GET) phải thấy
   `{"status":"ok","service":"sell-bot-gas-reconciler"}`.

Khi sửa `Code.gs`, phải **Deploy → Manage deployments → Edit → Version:
New version → Deploy** thì Web App mới chạy code mới; URL giữ nguyên.

## Hành vi và mã lỗi

- Chữ ký HMAC-SHA256 trên chuỗi
  `shop_code|payment_code|amount|created_after|timestamp|nonce`, lệch
  timestamp tối đa 5 phút, nonce dùng một lần trong 10 phút
  (CacheService) — sai bất kỳ điều nào trả `error` với mã
  `invalid_signature` / `stale_timestamp` / `replayed_nonce` /
  `shop_mismatch` / `invalid_request`.
- Đăng nhập VCB: phiên được cache 8 phút; lịch sử quét tối đa 10 trang ×
  20 giao dịch từ ngày tạo payment intent. Chỉ giao dịch có nội dung chứa
  đúng `payment_code` mới được trả về, kèm `bank_tx_id`, `amount`,
  `description`, `transacted_at`. Số tiền lệch vẫn trả `matched` với số
  tiền thật — sell-bot đưa vào đối soát thủ công.
- Captcha: script **không tự giải captcha** (gửi giá trị rỗng như bản tiền
  thân). Ngân hàng siết captcha thì trả `vcb_captcha_required`; sai thông
  tin đăng nhập trả `vcb_login_failed`; lỗi giao thức/mạng trả
  `vcb_protocol_error` / `vcb_history_failed`. Không bao giờ im lặng trả
  `not_found` khi đăng nhập lỗi, để sell-bot báo cho chủ shop.
- Thư viện mã hoá CryptoJS + JSEncrypt được nạp từ CDN cdnjs khi chạy
  (Apps Script không có sẵn AES/RSA). Nếu shop không muốn phụ thuộc CDN,
  thay hai URL đầu file bằng bản tự host và giữ nguyên phiên bản.

## Lưu ý vận hành

- `SHARED_SECRET` đổi được: sửa Script Property và cập nhật onboarding
  sell-bot trong cùng một lần bảo trì; payment intent đang chờ vẫn đối
  soát được vì mã chuyển khoản không đổi.
- Không chia sẻ endpoint + secret cho shop khác; mỗi shop một bản triển
  khai, một secret riêng.
- Quota Apps Script (UrlFetch/ngày, thời gian chạy) đủ cho một shop nhỏ;
  shop đông giao dịch cân nhắc client VCB trực tiếp sau payment adapter
  (mặc định tắt, xem docs thanh toán).
