# Vận hành kho, hỗ trợ/bảo hành và báo cáo

## Vận hành kho

- Nhập kho hàng loạt theo biến thể, kiểm tra trùng trước khi lưu; tồn thấp chạm ngưỡng thì bot nhắc chủ shop.
- Món lỗi chưa bán: huỷ (void) có audit; món đã bán không sửa lịch sử.
- Kiểm kê định kỳ: đối chiếu tồn khả dụng + đang giữ + đã bán với số món đã nhập; chênh lệch phải có bản ghi giải thích.

## Hỗ trợ và bảo hành

- Ticket bảo hành xử lý theo [chính sách](../01-product/warranty-refund-policy.md): đổi món, hoàn ví hoặc từ chối kèm lý do; mọi xử lý ghi audit và thông báo khách.
- Ticket quá hạn phản hồi cam kết: hệ thống nhắc chủ shop; nền tảng chỉ can thiệp khi shop không phản hồi kéo dài theo điều khoản gói dịch vụ.
- Đối soát thủ công (sai mã/thiếu/thừa tiền) xử lý trong hàng chờ riêng, cộng ví/hoàn có bút toán và lý do.

## Báo cáo

- Chủ shop: doanh thu, số đơn, nạp ví, hoàn bảo hành, tồn kho theo biến thể, sản phẩm bán chạy — theo ngày/tháng, chỉ số liệu shop mình.
- Nền tảng: số shop hoạt động, dùng thử sắp hết hạn, lỗi đối soát theo shop, mức dùng giới hạn gói — không báo cáo nội dung kho hay chi tiết khách của shop.
- Số liệu tiền đối chiếu được với sổ cái và giao dịch ngân hàng đã khớp; báo cáo không sửa được số gốc.
