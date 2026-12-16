# ADR-0005: Giao hàng từ kho mã hoá, giữ hàng trong transaction

Trạng thái: Đã chốt, 2026-12-16.

## Quyết định

Món kho lưu mã hoá, vòng đời available/reserved/sold/void. Đơn chờ thanh toán giữ món có hạn bằng cập nhật có điều kiện trong transaction; thanh toán khớp mới chuyển sold và tạo delivery cùng transaction. Biến thể giao tay là tuỳ chọn cấu hình, đi qua hàng chờ xác nhận của chủ shop.

## Lý do

Chống bán trùng món cuối, chống giao khi chưa khớp tiền, và bảo vệ nội dung kho khi CSDL bị lộ. Sửa trực tiếp các yếu điểm kho plaintext/không giữ hàng của bot tiền thân.

## Hệ quả và đánh đổi

Quản lý khoá mã hoá trở thành trách nhiệm vận hành nghiêm túc: mất khoá là mất kho. Giữ hàng có hạn cần worker thả hàng và xử lý chuyển khoản đến muộn qua đối soát thủ công.
