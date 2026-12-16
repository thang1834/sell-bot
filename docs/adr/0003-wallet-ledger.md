# ADR-0003: Ví và sổ cái thay số dư sửa tay

Trạng thái: Đã chốt, 2026-12-16.

## Quyết định

Số dư ví chỉ thay đổi qua bút toán append-only trong wallet_ledger với idempotency_key duy nhất; wallets.balance là giá trị suy ra ghi cùng transaction. Không sửa/xoá bút toán, điều chỉnh bằng bút toán ngược.

## Lý do

Bot tiền thân sửa số dư trực tiếp trong bảng tính: không tra soát được, đối soát trùng cộng hai lần, khiếu nại không có chứng cứ. Sổ cái giải quyết cả ba và là nền cho báo cáo/hoàn tiền/referral.

## Hệ quả và đánh đổi

Thêm một lớp service và ràng buộc dữ liệu; mọi luồng tiền phải đi qua service ví. Đây là chi phí bắt buộc cho hệ thống giữ tiền khách.
