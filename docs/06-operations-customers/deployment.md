# Checklist deploy thử một shop (VPS + Docker + Caddy)

Gói deploy thử gồm `deploy/` (compose production + Caddy HTTPS +
`install.sh`), `gas-reconciler/` (Apps Script đối soát VCB của shop),
`scripts/seed_trial_shop.py` (dữ liệu thử) và `scripts/smoke_test.py`
(kiểm tra sau deploy). Chưa có thông tin thật nào trong repo: VPS/domain,
token bot, tài khoản VCB và Telegram ID admin do operator cung cấp khi
chạy thật.

## 0. Chuẩn bị

- [ ] VPS Ubuntu (2 GB RAM trở lên), mở cổng 22/80/443, đăng nhập SSH được.
- [ ] Domain/subdomain (ví dụ `bot.example.com`) có bản ghi DNS `A` trỏ về
      IP của VPS; kiểm tra `dig +short bot.example.com` trả đúng IP trước
      khi cài, nếu không Caddy không lấy được chứng chỉ HTTPS.
- [ ] Bot nền tảng qua BotFather (token dùng cho `PLATFORM_BOT_TOKEN`) và
      bot của shop thử (token nhập khi onboarding, không để trong `.env`).
- [ ] Telegram ID của quản trị nền tảng/chủ shop thử.
- [ ] Tài khoản Google của shop để triển khai GAS đối soát và tài khoản
      Vietcombank nhận tiền của shop (xem
      [gas-reconciler/README.md](../../gas-reconciler/README.md)).

## 1. Cài đặt trên VPS

```bash
git clone https://github.com/thang1834/sell-bot.git
cd sell-bot
DOMAIN=bot.example.com \
PLATFORM_ADMIN_TELEGRAM_IDS=<telegram-id-admin> \
PLATFORM_BOT_TOKEN=<token-bot-nen-tang> \
bash deploy/install.sh
```

`install.sh` idempotent: kiểm tra/cài Docker, clone hoặc fast-forward
checkout, tạo `.env` lần đầu với `ENCRYPTION_MASTER_KEY`,
`POSTGRES_PASSWORD`, `WEBHOOK_SECRET` sinh ngẫu nhiên bằng `openssl`
(không in ra log, file `chmod 600`, không ghi đè `.env` cũ), chạy
migration Alembic, rồi `docker compose` với
[deploy/docker-compose.prod.yml](../../deploy/docker-compose.prod.yml)
(app + PostgreSQL + Redis + Caddy, volume bền, healthcheck,
`restart: unless-stopped`; PostgreSQL/Redis không mở cổng ra ngoài).
Thiếu giá trị thật, script dừng và liệt kê khóa cần điền trong `.env`,
điền xong chạy lại là tiếp tục.

- [ ] Sao lưu `ENCRYPTION_MASTER_KEY` ra nơi riêng (mất khóa = không giải
      mã được token bot/secret/kho đã lưu).
- [ ] `docker compose --env-file .env -f deploy/docker-compose.prod.yml ps`
      thấy app/postgres/redis/caddy đều up/healthy.
- [ ] Mở `https://bot.example.com` thấy phản hồi HTTPS hợp lệ (chứng chỉ
      Let's Encrypt do Caddy tự lấy).

## 2. Kiểm tra sau deploy (smoke test)

```bash
docker compose --env-file .env -f deploy/docker-compose.prod.yml \
  exec app python scripts/smoke_test.py
```

Kiểm tra settings, CSDL, Redis, URL HTTPS, webhook từng bot shop (không in
token) và probe GAS ký HMAC bằng mã thanh toán giả (kỳ vọng `not_found`).
Trước khi onboarding, mục shop-bot/GAS sẽ FAIL "chưa onboard" là đúng;
sau onboarding phải PASS toàn bộ, mã thoát khác 0 nếu còn FAIL.

## 3. Seed shop thử và onboarding

```bash
docker compose --env-file .env -f deploy/docker-compose.prod.yml \
  exec -e CONFIRM_SEED_TRIAL_SHOP=yes app \
  python scripts/seed_trial_shop.py
```

Seed tạo gói dùng thử, shop `trial-shop`, danh mục/sản phẩm/biến thể mẫu
10.000đ và 5 món kho **dữ liệu giả**, idempotent theo slug, không mở bán.
Sau đó onboarding theo [shop-onboarding.md](shop-onboarding.md): gắn token
bot shop (kiểm tra getMe, lưu mã hoá), nhập VietQR, triển khai GAS theo
[gas-reconciler/README.md](../../gas-reconciler/README.md) rồi nhập
endpoint + shared secret, chạy lại smoke test, mở bán.

## 4. Mua thử số tiền nhỏ

- [ ] Chủ shop tự mua món thử bằng chuyển khoản thật số tiền nhỏ: QR đúng
      số tiền/nội dung mã, bấm Kiểm tra thanh toán hoặc chờ worker đối
      soát, nhận nội dung giao + biên nhận + hạn bảo hành.
- [ ] Nạp ví một khoản nhỏ, mua bằng ví, kiểm tra sổ cái/báo cáo.
- [ ] Chủ shop nhận thông báo đơn mới/nạp tiền; khách nhận thông báo giao.
- [ ] Tạo ticket bảo hành thử, đổi/hoàn theo chính sách, kiểm tra ví.
- [ ] Kiểm tra log không chứa token/secret/nội dung kho:
      `docker compose ... logs app --tail=200`.

## 5. Sao lưu và lùi phiên bản

- Sao lưu hằng ngày bằng `scripts/backup_db.py` (pg_dump, giữ 14 bản) ra
  nơi lưu tách biệt; khóa mã hoá sao lưu riêng. Khôi phục thử bằng
  `scripts/restore_db.py` (mặc định chỉ liệt kê, khôi phục thật cần xác
  nhận rõ ràng) trước khi cần thật.
- Lùi phiên bản: `git checkout <commit-trước>` rồi chạy lại
  `bash deploy/install.sh` (không ghi đè `.env`); migration chỉ lùi khi đã
  kiểm chứng downgrade trên bản sao CSDL. Đơn đang chờ/giữ hàng nằm trong
  CSDL nên sống qua restart; worker tiếp tục đối soát sau khi lên lại.
- Nâng cấp: `git pull --ff-only` + `bash deploy/install.sh` (migration
  chạy trước khi app mới nhận update).

## Nguyên tắc vận hành

1. Webhook production có secret riêng; polling chỉ dùng khi phát triển.
2. Healthcheck app/CSDL/Redis; cảnh báo khi đối soát GAS lỗi liên tục
   theo shop (mã lỗi rõ ràng, không im lặng).
3. Log tập trung, không chứa secret/nội dung kho; tra cứu theo shop/đơn.
4. Shop mới mở bán bằng cấu hình trong CSDL, không triển khai lại ứng dụng.
5. VCB trực tiếp và thẻ/crypto vẫn tắt mặc định cho tới khi operator xác
   nhận điều kiện bật thật (xem docs thanh toán).
