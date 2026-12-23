# sell-bot

Nền tảng bot bán hàng trên Telegram cho sản phẩm số, thiết kế **đa shop (multi-tenant) ngay từ đầu** để vận hành một shop của mình trước và bán nền tảng cho shop khác sau. Mỗi shop có bot Telegram, danh mục, kho, ví khách, đơn hàng và tài khoản nhận thanh toán riêng; dữ liệu cách ly theo `shop_id`.

Sản phẩm điển hình: tài khoản riêng, slot team/family, key kích hoạt, credit và API token — bán theo biến thể *thời hạn × bảo hành (KBH/BH24H/BHF) × hình thức giao*, giao tự động từ kho ngay sau khi thanh toán, hoặc giao tay với biến thể được cấu hình riêng.

## Trạng thái

**GĐ0 (1–8), GĐ1 (9–24), GĐ2 (25–36) và GĐ3 (37–44) đã triển khai, chưa deploy production.** GĐ0+GĐ1: quản trị nền tảng/gói dịch vụ/giới hạn, onboarding shop (token bot mã hoá + kiểm tra getMe, VietQR, GAS ký HMAC), danh mục/sản phẩm/biến thể/kho mã hoá, thẻ sản phẩm tìm kiếm/phân trang, giữ hàng chống bán trùng, ví + sổ cái, nạp QR và đối soát VCB qua GAS chống trùng giao dịch, mua bằng ví/chuyển khoản, giao tự động/giao tay, đơn hàng của tôi, thông báo chủ shop và worker đối soát. GĐ2 thêm: quản trị catalog/kho trong bot (sửa giá/ẩn hiện/thứ tự, huỷ món lỗi, cảnh báo tồn thấp), ticket bảo hành đổi/hoàn ví theo chính sách (BHF hoàn tỉ lệ thời gian còn lại, KBH từ chối có lý do), mã giảm giá giới hạn lượt/tổng/theo khách chống dùng trùng, đăng ký nhận tin khi có hàng, broadcast theo gói có opt-out và báo cáo gửi, báo cáo doanh thu/đơn/tồn/nạp + CSV, chặn khách/giới hạn mua theo biến thể/rate-limit nhạy cảm, đối soát thủ công sai mã/thiếu/thừa chống trùng giao dịch, script sao lưu/khôi phục/xuất dữ liệu từng shop, audit log + tra cứu ví/đơn (migration 0003). GĐ3 thêm: referral + hoa hồng ví theo chính sách shop (chống tự giới thiệu/vòng, chỉ trả khi đơn thanh toán, sổ cái idempotent), hạng khách thân thiết giảm giá ở checkout, flash sale theo khung giờ giới hạn suất chống bán vượt, Mini App cửa hàng trong Telegram (xác thực initData HMAC theo token bot từng shop, mua bằng ví qua cùng service layer), API công khai theo shop (khoá hash, hiện một lần, rate-limit) + webhook đơn thanh toán/giao hàng ký HMAC retry có giới hạn, client VCB trực tiếp sau payment adapter (thông tin đăng nhập từng shop mã hoá, cache phiên, phân trang lịch sử, fallback GAS), thanh toán Telegram Stars (invoice/pre-checkout/successful-payment, dedupe charge), thống kê xu hướng + dự báo nhập kho (migration 0004).

**Chưa bật/kiểm chứng thật:** VCB trực tiếp mặc định tắt (cần `VCB_DIRECT_ENABLED`, shop chọn adapter, hằng số giao thức trong `.env` do operator xác nhận với ngân hàng thật; captcha không tự giải, lỗi thì fallback GAS); thẻ/crypto chỉ có cấu hình tắt mặc định, chưa tích hợp nhà cung cấp vì chưa có nhu cầu/điều kiện pháp lý; Mini App cần domain HTTPS công khai khi deploy (`MINI_APP_BASE_URL`); Stars/API/webhook chưa kiểm chứng với Telegram/hệ ngoài thật; chưa kiểm chứng PostgreSQL/Redis/GAS thật ngoài CI và mock; pg_dump/pg_restore thật chưa chạy.

Partner API bán sỉ đã có (partner theo shop, số dư riêng, giá sỉ theo bậc/min-qty, mua qua API với Idempotency-Key bắt buộc — xem [docs/03-backend-data/partner-api.md](docs/03-backend-data/partner-api.md), migration 0005). Đồng bộ Google Sheets + sao lưu Drive theo shop đã có, PostgreSQL vẫn là nguồn sự thật. Hai đường xác thực Google: OAuth tài khoản Google của shop (`GOOGLE_OAUTH_CLIENT_ID/SECRET/REFRESH_TOKEN`, đủ 3 biến thì ưu tiên OAuth — file sao lưu thuộc tài khoản shop nên tránh lỗi quota `403` của service account; script `scripts/google_oauth_setup.py` lấy refresh token qua consent offline, scope spreadsheets + drive.file) hoặc service account như cũ khi chưa cấu hình OAuth. Đã kiểm chứng thật 19/12/2026: đồng bộ Sheets (4 tab, 17 dòng, chỉ số liệu vận hành, không nội dung kho) và sao lưu Drive bằng OAuth tài khoản shop chạy; refresh token chỉ nằm trong `.env` phía server, không commit vào repo. Gói deploy thử một shop đã sẵn sàng (chưa deploy thật): `deploy/` compose production + Caddy HTTPS + `install.sh` idempotent sinh secret vào `.env`, `gas-reconciler/` Apps Script đối soát VCB từng shop ký HMAC, `scripts/seed_trial_shop.py` dữ liệu thử idempotent, `scripts/smoke_test.py` kiểm tra sau deploy — checklist từng bước ở [docs/06-operations-customers/deployment.md](docs/06-operations-customers/deployment.md).

Chạy local: tạo `.env` từ [.env.example](.env.example) với giá trị thật, `pip install -e ".[dev]"`, `alembic upgrade head`, rồi `python -m sell_bot`. Hoặc `docker compose up --build` (app + PostgreSQL + Redis, có healthcheck). Kiểm thử: `pytest`, `ruff check src tests scripts migrations`, `python scripts/check_links.py`.

Quyết định đã chốt (16/12/2026):

- Stack: Python + aiogram 3 + PostgreSQL + Redis + Alembic + Docker Compose ([ADR-0001](docs/adr/0001-stack.md)).
- Đa shop/bán nền tảng, một tiến trình multibot ([ADR-0002](docs/adr/0002-multi-tenant.md)).
- Thanh toán hybrid: QR VietQR + GAS đối soát VCB của từng shop, nền tảng không giữ mật khẩu ngân hàng ([ADR-0004](docs/adr/0004-vcb-hybrid-payment.md)).
- Ví khách theo từng shop, mọi biến động qua sổ cái ([ADR-0003](docs/adr/0003-wallet-ledger.md)).

## Tài liệu

Mục lục đầy đủ: [docs/README.md](docs/README.md). Nguyên tắc giao diện bot: [DESIGN.md](DESIGN.md). Catalog tính năng đánh số (nguồn tạo issue/Project): [docs/01-product/feature-catalog.md](docs/01-product/feature-catalog.md).

## Quy ước

- Định danh và comment trong mã nguồn: tiếng Anh chuyên nghiệp. Chuỗi hiển thị cho người dùng: tiếng Việt và tiếng Anh (vi/en).
- Không commit secret thật (token bot, shared secret, thông tin ngân hàng, nội dung kho). Chỉ có tên biến và giá trị giả trong [.env.example](.env.example).
- Thay đổi đáng kể ghi vào [CHANGELOG.md](CHANGELOG.md).

## Giấy phép

MITNC-1.0 (source-available, not OSI-approved; earlier releases keep old license) — xem [LICENSE](LICENSE).
