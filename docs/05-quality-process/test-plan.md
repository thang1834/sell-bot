# Kế hoạch kiểm thử

Catalog tính năng: [feature-catalog.md](../01-product/feature-catalog.md). Tính năng chỉ đóng khi có kiểm thử tương ứng xanh trong CI.

## Lớp kiểm thử

- **Unit:** định dạng tiền/thời gian, tính giá giảm, hạn bảo hành, chữ ký HMAC, chuẩn hoá mã chuyển khoản.
- **Service/CSDL:** ví/sổ cái, giữ kho, đơn, đối soát với GAS giả lập (mock), phân quyền và cách ly tenant trên PostgreSQL thật trong CI.
- **Handler bot:** luồng hội thoại bằng update giả lập, callback cũ/sai shop, bấm hai lần.
- **Thủ công có kịch bản:** mua thật số tiền nhỏ trên shop thử, nạp ví, bảo hành đổi/hoàn, onboarding shop mới.

## Ca kiểm thử bắt buộc

1. **Mua đồng thời món cuối:** hai khách cùng mua biến thể còn một món (ví và chuyển khoản) — đúng một đơn thành công, người còn lại nhận thông báo hết hàng, không ai mất tiền oan.
2. **Đối soát trùng:** GAS trả cùng giao dịch nhiều lần, khách bấm kiểm tra đồng thời worker chạy — chỉ một lần cộng ví/giao hàng, sổ cái một bút toán.
3. **Hết hạn giữ hàng:** đơn chờ thanh toán quá hạn thì món được thả bán cho người khác; chuyển khoản đến muộn vào đối soát thủ công, không giao món đã bán.
4. **Cách ly tenant:** dùng ID sản phẩm/đơn/ví của shop A trong bot shop B — bị từ chối như không tồn tại; báo cáo shop B không chứa số liệu shop A.
5. **Ví không âm và rollback:** trừ ví khi kho vừa hết, lỗi giữa chừng khi giao — số dư và kho không đổi.
6. **Sai tiền:** chuyển khoản thiếu/thừa/sai mã không tự giao/cộng, vào hàng chờ đối soát thủ công.
7. **Bảo hành:** đổi món lấy kho mới đúng biến thể, hoàn ví đúng tỉ lệ BHF, ticket ngoài hạn bị từ chối kèm lý do.
8. **Giới hạn gói:** shop vượt giới hạn sản phẩm/broadcast bị chặn tạo mới nhưng khách vẫn xem đơn cũ; hết hạn gói ngừng bán sau ân hạn.
9. **Bảo mật:** callback giả mạo vai quản trị bị chặn; endpoint GAS sai chữ ký/nonce cũ bị từ chối; log không chứa token/nội dung kho.
10. **Khôi phục sao lưu:** khôi phục bản sao gần nhất lên môi trường thử và kiểm tra giải mã mẫu dữ liệu.

## Dữ liệu kiểm thử

Dùng shop/khách/sản phẩm giả lập hoàn toàn; không dùng token bot thật, tài khoản ngân hàng thật hay nội dung kho thật trong test/CI.
