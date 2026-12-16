# Định dạng tiền/thời gian và thông báo

## Tiền

- Đơn vị lưu trữ: số nguyên đồng (VND), không dùng số thực cho tiền.
- Hiển thị: dấu chấm phân cách nghìn, hậu tố `đ`, ví dụ `160.000đ`, `3.000.000đ`. Số âm trong sổ cái hiển thị `-50.000đ`.
- Giá biến thể, tổng đơn, số dư và báo cáo dùng cùng một hàm định dạng; bản tiếng Anh giữ nguyên định dạng số và ghi `VND` nếu cần phân biệt.

## Thời gian

- Lưu trữ UTC trong CSDL; hiển thị múi giờ Việt Nam (`Asia/Ho_Chi_Minh`), định dạng `dd/MM/yyyy HH:mm`.
- Hạn thanh toán/giữ hàng hiển thị cả thời điểm hết hạn và số phút còn lại.
- Hạn bảo hành hiển thị ngày giờ hết hạn cụ thể, không chỉ ghi "bảo hành full".

## Thông báo

| Sự kiện | Người nhận | Kênh |
|---|---|---|
| Giao hàng thành công | Khách | Tin nhắn mới kèm nội dung giao |
| Nạp ví thành công | Khách | Tin nhắn mới kèm số dư mới |
| Đơn chờ giao tay | Chủ shop | Tin nhắn mới kèm nút xử lý |
| Đơn mới/nạp tiền | Chủ shop | Tin nhắn mới, gom nếu dồn dập |
| Sắp hết kho | Chủ shop | Tin nhắn khi chạm ngưỡng, không lặp mỗi đơn |
| Ticket bảo hành mới/cập nhật | Shop/khách tương ứng | Tin nhắn mới kèm trạng thái |
| Có hàng trở lại | Khách đã đăng ký | Tin nhắn mới, một lần cho mỗi đăng ký |
| Broadcast | Khách của shop | Theo giới hạn tần suất và từ chối nhận |

Nguyên tắc: thông báo tiền và giao hàng không bao giờ chỉ sửa tin nhắn cũ (khách cần thấy tin mới); thông báo điều hướng thường thì sửa tại chỗ. Mọi thông báo ghi rõ shop nào gửi khi khách dùng nhiều shop.
