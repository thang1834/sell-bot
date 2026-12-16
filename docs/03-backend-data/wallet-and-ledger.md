# Ví và sổ cái

Quyết định: [ADR-0003](../adr/0003-wallet-ledger.md). Đây là điểm sửa trực tiếp yếu điểm của bot tiền thân (sửa số dư trực tiếp trong bảng tính, không tra soát được, đối soát trùng cộng hai lần).

## Nguyên tắc

1. **Ví riêng từng shop:** một khách có một ví tại mỗi shop; không chuyển số dư giữa các shop.
2. **Mọi biến động là một bút toán** trong `ledger_entries`: nạp tiền, trừ mua hàng, hoàn bảo hành, hoa hồng referral, điều chỉnh thủ công của chủ shop. Không có đường nào sửa `wallets.balance` ngoài service ví.
3. **Sổ cái append-only:** không sửa/xoá bút toán; sai thì ghi bút toán điều chỉnh ngược kèm lý do và audit log.
4. **Idempotency:** mỗi bút toán có `idempotency_key` duy nhất suy ra từ sự kiện gốc (mã giao dịch ngân hàng, mã đơn, mã ticket). Gọi lại cùng sự kiện trả kết quả cũ, không ghi thêm.
5. **Số dư không âm:** trừ ví kiểm tra số dư trong cùng transaction với khoá dòng ví; không đủ tiền thì đơn không chuyển trạng thái.

## Luồng ghi bút toán

```text
BEGIN
  khoá dòng wallets (SELECT ... FOR UPDATE)
  kiểm tra idempotency_key chưa tồn tại
  tính balance_after, kiểm tra không âm khi trừ
  INSERT ledger_entries
  UPDATE wallets.balance = balance_after
COMMIT
```

Mua hàng bằng ví gộp trừ ví + xuất kho + tạo delivery trong một transaction duy nhất; bất kỳ bước nào lỗi thì toàn bộ rollback, khách không mất tiền mà không có hàng.

## Tra soát

Chủ shop xem lịch sử ví của khách trong shop mình; khách xem lịch sử của mình. Báo cáo doanh thu/nạp ví tính từ sổ cái và đơn, đối chiếu được với `payment_transactions` đã khớp.
