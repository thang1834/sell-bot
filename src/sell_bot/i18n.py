"""User-facing strings in Vietnamese and English, kept apart from logic."""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "choose_language": {
        "vi": "Chào bạn! Vui lòng chọn ngôn ngữ.",
        "en": "Hello! Please choose your language.",
    },
    "welcome": {
        "vi": "Chào {name}, chào mừng bạn đến với {shop}.",
        "en": "Hi {name}, welcome to {shop}.",
    },
    "welcome_platform": {
        "vi": "Chào {name}, đây là bot quản trị nền tảng sell-bot.",
        "en": "Hi {name}, this is the sell-bot platform admin bot.",
    },
    "menu_buy": {"vi": "Mua hàng", "en": "Shop"},
    "menu_orders": {"vi": "Đơn hàng của tôi", "en": "My orders"},
    "menu_topup": {"vi": "Nạp tiền", "en": "Top up"},
    "menu_support": {"vi": "Bảo hành/Hỗ trợ", "en": "Warranty/Support"},
    "menu_language": {"vi": "Ngôn ngữ", "en": "Language"},
    "coming_soon": {
        "vi": "Tính năng này đang được triển khai, mời bạn quay lại sau.",
        "en": "This feature is being built, please come back soon.",
    },
    "language_saved": {"vi": "Đã lưu ngôn ngữ Tiếng Việt.", "en": "Language saved: English."},
    "rate_limited": {
        "vi": "Bạn thao tác hơi nhanh, vui lòng thử lại sau ít giây.",
        "en": "You are going a bit fast, please try again in a few seconds.",
    },
    "no_permission": {
        "vi": "Bạn không có quyền thực hiện thao tác này.",
        "en": "You do not have permission to do that.",
    },
    "your_role": {"vi": "Vai trò của bạn: {role}", "en": "Your role: {role}"},
    "shop_info": {
        "vi": "Shop: {shop}\nTrạng thái: {status}",
        "en": "Shop: {shop}\nStatus: {status}",
    },
    "platform_shops": {
        "vi": "Tổng số shop trên nền tảng: {count}",
        "en": "Total shops on the platform: {count}",
    },
    "unknown_shop_bot": {
        "vi": "Bot này chưa được gắn với shop nào đang hoạt động.",
        "en": "This bot is not linked to any active shop.",
    },
}

STRINGS.update(
    {
        "btn_prev": {"vi": "‹ Trước", "en": "‹ Prev"},
        "btn_next": {"vi": "Sau ›", "en": "Next ›"},
        "btn_home": {"vi": "Menu chính", "en": "Main menu"},
        "btn_back": {"vi": "‹ Quay lại", "en": "‹ Back"},
        "btn_search": {"vi": "Tìm kiếm", "en": "Search"},
        "btn_in_stock": {"vi": "Chỉ còn hàng", "en": "In stock only"},
        "btn_cancel": {"vi": "Huỷ", "en": "Cancel"},
        "btn_check_payment": {"vi": "Kiểm tra thanh toán", "en": "Check payment"},
        "btn_pay_wallet": {"vi": "Thanh toán bằng ví", "en": "Pay with wallet"},
        "btn_pay_qr": {"vi": "Chuyển khoản QR", "en": "Bank transfer QR"},
        "categories_title": {
            "vi": "Trang chủ › Danh mục\nChọn danh mục:",
            "en": "Home › Categories\nPick a category:",
        },
        "no_categories": {
            "vi": "Shop chưa có danh mục nào.",
            "en": "This shop has no categories yet.",
        },
        "products_title": {
            "vi": "Trang chủ › {category}\nTrang {page}/{pages}",
            "en": "Home › {category}\nPage {page}/{pages}",
        },
        "no_products": {"vi": "Chưa có sản phẩm nào.", "en": "No products yet."},
        "out_of_stock": {"vi": "Hết hàng", "en": "Out of stock"},
        "in_stock_count": {"vi": "Còn {count}", "en": "{count} left"},
        "manual_delivery": {"vi": "Giao tay", "en": "Manual delivery"},
        "auto_delivery": {"vi": "Giao tự động", "en": "Instant delivery"},
        "choose_variant": {"vi": "Chọn biến thể:", "en": "Choose a variant:"},
        "choose_qty": {"vi": "Chọn số lượng:", "en": "Choose quantity:"},
        "confirm_title": {
            "vi": "Xác nhận mua\n{product} — {variant}\nSố lượng: {qty}\nĐơn giá: {price}\nTổng tiền: {total}\nSố dư ví: {balance}\nSố dư sau khi trừ: {after}",
            "en": "Confirm purchase\n{product} — {variant}\nQuantity: {qty}\nUnit price: {price}\nTotal: {total}\nWallet balance: {balance}\nBalance after: {after}",
        },
        "insufficient_balance": {
            "vi": "Số dư ví không đủ, vui lòng nạp thêm hoặc chuyển khoản QR.",
            "en": "Wallet balance is not enough; top up or pay by QR transfer.",
        },
        "pay_qr_title": {
            "vi": "Chuyển khoản {amount}\nMã chuyển khoản: <code>{code}</code>\nHạn thanh toán: {expires} (còn {minutes} phút)\nQuét QR hoặc chuyển đúng số tiền và nội dung mã.",
            "en": "Transfer {amount}\nPayment code: <code>{code}</code>\nPay before: {expires} ({minutes} min left)\nScan the QR or transfer the exact amount with this code.",
        },
        "payment_not_found": {
            "vi": "Chưa thấy giao dịch khớp mã. Nếu bạn vừa chuyển, chờ ít phút rồi kiểm tra lại.",
            "en": "No matching transfer yet. If you just paid, wait a few minutes and check again.",
        },
        "topup_title": {
            "vi": "Nạp tiền vào ví\nSố dư hiện tại: {balance}\nChọn số tiền hoặc gửi số tiền muốn nạp.",
            "en": "Top up wallet\nCurrent balance: {balance}\nPick an amount or send the amount.",
        },
        "topup_success": {
            "vi": "Nạp ví thành công {amount}. Số dư mới: {balance}.",
            "en": "Top-up of {amount} succeeded. New balance: {balance}.",
        },
        "wallet_title": {
            "vi": "Ví của bạn tại shop này: {balance}",
            "en": "Your wallet at this shop: {balance}",
        },
        "delivered_title": {
            "vi": "Đơn #{order} đã giao\n{product} — {variant}\nHạn bảo hành: {warranty}",
            "en": "Order #{order} delivered\n{product} — {variant}\nWarranty until: {warranty}",
        },
        "awaiting_delivery": {
            "vi": "Đơn #{order} đã thanh toán, đang chờ shop giao tay. Bạn sẽ nhận thông báo khi giao xong.",
            "en": "Order #{order} is paid and awaiting manual delivery. We will notify you.",
        },
        "orders_title": {
            "vi": "Đơn hàng của tôi (trang {page}/{pages})",
            "en": "My orders (page {page}/{pages})",
        },
        "no_orders": {"vi": "Bạn chưa có đơn nào.", "en": "You have no orders yet."},
        "order_detail": {
            "vi": "Đơn #{order}\n{product} — {variant} x{qty}\nTổng tiền: {total}\nTrạng thái: {status}\nHạn bảo hành: {warranty}",
            "en": "Order #{order}\n{product} — {variant} x{qty}\nTotal: {total}\nStatus: {status}\nWarranty until: {warranty}",
        },
        "search_prompt": {
            "vi": "Gửi tên sản phẩm cần tìm.",
            "en": "Send the product name to search.",
        },
        "invalid_amount": {"vi": "Số tiền không hợp lệ.", "en": "Invalid amount."},
        "support_title": {
            "vi": "Bảo hành/Hỗ trợ: mở Đơn hàng của tôi, chọn đơn cần hỗ trợ. Ticket bảo hành sẽ có ở giai đoạn sau.",
            "en": "Warranty/Support: open My orders and pick the order. Warranty tickets arrive in the next phase.",
        },
        "cancelled": {
            "vi": "Đã huỷ đơn và thả giữ hàng.",
            "en": "Order cancelled and stock released.",
        },
        "admin_only": {
            "vi": "Lệnh này dành cho chủ shop/nhân viên shop.",
            "en": "This command is for shop owners/staff.",
        },
        "done": {"vi": "Đã xong: {detail}", "en": "Done: {detail}"},
        "error_generic": {
            "vi": "Không thực hiện được: {detail}",
            "en": "Could not complete: {detail}",
        },
    }
)

STRINGS.update(
    {
        "btn_promo": {"vi": "Nhập mã giảm giá", "en": "Enter promo code"},
        "promo_prompt": {"vi": "Gửi mã giảm giá.", "en": "Send your promo code."},
        "promo_applied": {
            "vi": "Mã {code} giảm {discount}. Tổng mới: {total}",
            "en": "Code {code} saves {discount}. New total: {total}",
        },
        "btn_stock_alert": {"vi": "Nhận tin khi có hàng", "en": "Notify me when in stock"},
        "stock_alert_on": {
            "vi": "Đã đăng ký. Shop nhập kho mới sẽ báo bạn một lần.",
            "en": "Subscribed. We will notify you once when stock arrives.",
        },
        "stock_alert_off": {"vi": "Đã huỷ nhận tin có hàng.", "en": "Stock alert cancelled."},
        "stock_back": {
            "vi": "Sản phẩm bạn chờ đã có hàng trở lại tại {shop}. Mở Mua hàng để xem.",
            "en": "The item you waited for is back in stock at {shop}. Open Shop to view.",
        },
        "btn_ticket": {"vi": "Báo lỗi/Bảo hành", "en": "Report issue/Warranty"},
        "ticket_prompt": {
            "vi": "Mô tả lỗi của món hàng (gửi một tin nhắn).",
            "en": "Describe the problem with this item (one message).",
        },
        "ticket_created": {
            "vi": "Đã tạo ticket bảo hành #{ticket}. Shop sẽ phản hồi trong 24 giờ làm việc.",
            "en": "Warranty ticket #{ticket} created. The shop replies within 24 working hours.",
        },
        "ticket_replaced": {
            "vi": "Ticket #{ticket}: shop đã đổi món mới cho bạn.",
            "en": "Ticket #{ticket}: the shop replaced your item.",
        },
        "ticket_refunded": {
            "vi": "Ticket #{ticket}: đã hoàn {amount} vào ví của bạn.",
            "en": "Ticket #{ticket}: {amount} refunded to your wallet.",
        },
        "ticket_rejected": {
            "vi": "Ticket #{ticket} bị từ chối: {reason}",
            "en": "Ticket #{ticket} was rejected: {reason}",
        },
        "my_tickets_title": {"vi": "Ticket bảo hành của tôi:", "en": "My warranty tickets:"},
        "no_tickets": {"vi": "Bạn chưa có ticket nào.", "en": "You have no tickets yet."},
        "support_title_v2": {
            "vi": "Bảo hành/Hỗ trợ: chọn đơn trong Đơn hàng của tôi rồi bấm Báo lỗi/Bảo hành, hoặc xem ticket đã tạo.",
            "en": "Warranty/Support: pick an order in My orders and tap Report issue, or view your tickets.",
        },
        "btn_my_tickets": {"vi": "Ticket của tôi", "en": "My tickets"},
        "broadcast_footer": {
            "vi": "\n\nGửi /broadcast_off để ngừng nhận thông báo khuyến mãi.",
            "en": "\n\nSend /broadcast_off to stop promotional messages.",
        },
        "broadcast_off_done": {
            "vi": "Đã tắt thông báo khuyến mãi từ shop này.",
            "en": "Promotional messages from this shop are off.",
        },
        "broadcast_on_done": {
            "vi": "Đã bật lại thông báo khuyến mãi từ shop này.",
            "en": "Promotional messages from this shop are on.",
        },
        "manual_credited": {
            "vi": "Shop đã đối soát thủ công và cộng {amount} vào ví của bạn.",
            "en": "The shop manually reconciled and credited {amount} to your wallet.",
        },
    }
)

STRINGS.update(
    {
        "btn_pay_stars": {"vi": "Thanh toán Telegram Stars", "en": "Pay with Telegram Stars"},
        "btn_miniapp": {"vi": "Mở cửa hàng Mini App", "en": "Open Mini App store"},
        "referral_title": {
            "vi": "Mã giới thiệu của bạn: <code>{code}</code>\nĐã giới thiệu: {count} khách\nHoa hồng đã nhận: {earned}",
            "en": "Your referral code: <code>{code}</code>\nReferred: {count} customers\nCommission earned: {earned}",
        },
        "referral_linked": {
            "vi": "Đã ghi nhận người giới thiệu. Mua hàng thành công sẽ tính hoa hồng cho họ.",
            "en": "Referrer recorded. Their commission applies to your paid orders.",
        },
        "referral_disabled": {
            "vi": "Shop chưa bật chương trình giới thiệu.",
            "en": "This shop has not enabled referrals.",
        },
        "loyalty_title": {
            "vi": "Hạng của bạn: {tier} (giảm {percent}%)\nTổng chi tiêu tại shop: {spent}",
            "en": "Your tier: {tier} ({percent}% off)\nLifetime spend at this shop: {spent}",
        },
        "loyalty_next": {
            "vi": "\nHạng tiếp theo {tier} ở mốc {min_spent}.",
            "en": "\nNext tier {tier} at {min_spent}.",
        },
        "loyalty_none": {"vi": "Chưa có hạng", "en": "No tier yet"},
        "flash_title": {"vi": "Flash sale đang chạy:", "en": "Live flash sales:"},
        "flash_none": {
            "vi": "Hiện không có flash sale nào.",
            "en": "No flash sale is live right now.",
        },
        "flash_line": {
            "vi": "Biến thể #{variant}: {price} · còn {remaining} suất · kết thúc {ends} (còn {minutes} phút)",
            "en": "Variant #{variant}: {price} · {remaining} left · ends {ends} ({minutes} min left)",
        },
        "miniapp_unavailable": {
            "vi": "Mini App chưa được cấu hình domain HTTPS cho shop này.",
            "en": "The Mini App HTTPS domain is not configured yet.",
        },
        "stars_invoice_title": {"vi": "Đơn #{order}", "en": "Order #{order}"},
        "stars_invoice_desc": {
            "vi": "Thanh toán {stars} Telegram Stars cho đơn #{order}",
            "en": "Pay {stars} Telegram Stars for order #{order}",
        },
    }
)


STRINGS.update(
    {
        "partner_created": {
            "vi": "Đã tạo partner #{id} ({code}). Cấp key bằng /admin_partner_key {id}.",
            "en": "Partner #{id} ({code}) created. Issue a key with /admin_partner_key {id}.",
        },
        "partner_none": {"vi": "Shop chưa có partner nào.", "en": "This shop has no partners yet."},
        "partner_list_title": {"vi": "Partner của shop:", "en": "Shop partners:"},
        "partner_line": {
            "vi": "#{id} {code} — {name} · {status} · số dư {balance}",
            "en": "#{id} {code} — {name} · {status} · balance {balance}",
        },
        "partner_key_created": {
            "vi": "Partner API key (chỉ hiện một lần, lưu ngay):\n<code>{key}</code>\nDùng header X-API-Key cho /api/partner/*.",
            "en": "Partner API key (shown once, save it now):\n<code>{key}</code>\nUse the X-API-Key header for /api/partner/*.",
        },
        "partner_key_revoked": {
            "vi": "Đã thu hồi partner API key.",
            "en": "Partner API key revoked.",
        },
        "partner_status_set": {
            "vi": "Partner #{id} nay ở trạng thái {status}.",
            "en": "Partner #{id} is now {status}.",
        },
        "partner_balance_set": {
            "vi": "Số dư partner mới: {balance}.",
            "en": "New partner balance: {balance}.",
        },
        "wholesale_tier_set": {
            "vi": "Biến thể #{variant}: từ {min_qty} món giá sỉ {price}/món.",
            "en": "Variant #{variant}: wholesale {price}/unit from {min_qty} units.",
        },
        "wholesale_tier_removed": {"vi": "Đã tắt bậc giá sỉ.", "en": "Wholesale tier disabled."},
        "min_order_qty_set": {
            "vi": "Biến thể #{variant}: số lượng mua tối thiểu {min_qty}.",
            "en": "Variant #{variant}: minimum order quantity {min_qty}.",
        },
        "usage_admin_partner_add": {
            "vi": "Cú pháp: /admin_partner_add &lt;mã&gt; &lt;tên partner&gt;",
            "en": "Usage: /admin_partner_add &lt;code&gt; &lt;partner name&gt;",
        },
        "usage_admin_partners": {"vi": "Cú pháp: /admin_partners", "en": "Usage: /admin_partners"},
        "usage_admin_partner_key": {
            "vi": "Cú pháp: /admin_partner_key &lt;partner_id&gt; [tên key]",
            "en": "Usage: /admin_partner_key &lt;partner_id&gt; [key name]",
        },
        "usage_admin_partner_revoke_key": {
            "vi": "Cú pháp: /admin_partner_revoke_key &lt;key_id&gt;",
            "en": "Usage: /admin_partner_revoke_key &lt;key_id&gt;",
        },
        "usage_admin_partner_status": {
            "vi": "Cú pháp: /admin_partner_suspend|resume &lt;partner_id&gt;",
            "en": "Usage: /admin_partner_suspend|resume &lt;partner_id&gt;",
        },
        "usage_admin_partner_adjust": {
            "vi": "Cú pháp: /admin_partner_adjust &lt;partner_id&gt; &lt;số tiền +/- &gt; [ghi chú]",
            "en": "Usage: /admin_partner_adjust &lt;partner_id&gt; &lt;amount +/- &gt; [note]",
        },
        "usage_admin_wholesale": {
            "vi": "Cú pháp: /admin_wholesale &lt;variant_id&gt; &lt;số lượng tối thiểu&gt; &lt;đơn giá sỉ&gt;",
            "en": "Usage: /admin_wholesale &lt;variant_id&gt; &lt;min quantity&gt; &lt;wholesale unit price&gt;",
        },
        "usage_admin_wholesale_off": {
            "vi": "Cú pháp: /admin_wholesale_off &lt;variant_id&gt; &lt;số lượng tối thiểu&gt;",
            "en": "Usage: /admin_wholesale_off &lt;variant_id&gt; &lt;min quantity&gt;",
        },
        "usage_admin_min_qty": {
            "vi": "Cú pháp: /admin_min_qty &lt;variant_id&gt; &lt;số lượng tối thiểu&gt;",
            "en": "Usage: /admin_min_qty &lt;variant_id&gt; &lt;minimum quantity&gt;",
        },
    }
)


STRINGS.update(
    {
        "event_new_order_wallet": {
            "vi": "Đơn mới #{order}: {product} x{qty}, {total} (ví).",
            "en": "New order #{order}: {product} x{qty}, {total} (wallet).",
        },
        "event_new_order_transfer": {
            "vi": "Đơn mới #{order}: {product} x{qty}, {total} (chuyển khoản).",
            "en": "New order #{order}: {product} x{qty}, {total} (bank transfer).",
        },
        "event_awaiting_delivery": {
            "vi": "Đơn #{order} chờ giao tay.",
            "en": "Order #{order} is awaiting manual delivery.",
        },
        "event_low_stock": {
            "vi": "Sắp hết kho: biến thể #{variant} còn {available} món.",
            "en": "Low stock: variant #{variant} has {available} items left.",
        },
        "event_topup": {
            "vi": "Nạp ví {amount} thành công, số dư {balance}.",
            "en": "Top-up of {amount} succeeded, balance {balance}.",
        },
        "event_warranty_ticket": {
            "vi": "Ticket bảo hành #{ticket} đơn #{order}: {reason}",
            "en": "Warranty ticket #{ticket} for order #{order}: {reason}",
        },
        "flash_remaining_label": {
            "vi": "FLASH còn {remaining} suất",
            "en": "FLASH {remaining} left",
        },
        "admin_send_stock": {
            "vi": "Gửi kho: mỗi dòng một món.",
            "en": "Send stock: one item per line.",
        },
        "admin_queue_title": {"vi": "Đơn chờ giao tay:", "en": "Orders awaiting manual delivery:"},
        "admin_queue_empty": {
            "vi": "Không có đơn chờ giao tay.",
            "en": "No orders awaiting manual delivery.",
        },
        "admin_send_delivery": {
            "vi": "Gửi nội dung giao: mỗi dòng một món.",
            "en": "Send delivery content: one item per line.",
        },
        "usage_generic": {"vi": "Cú pháp: {usage}", "en": "Usage: {usage}"},
        "admin_menu_text": {
            "vi": "Quản trị shop:\n/admin_categories · /admin_products [category_id]\n/admin_edit_category &lt;id&gt; name|sort|hide|show &lt;value&gt;\n/admin_edit_product &lt;id&gt; name|sort|hide|show &lt;value&gt;\n/admin_edit_variant &lt;id&gt; price|label|hide|show &lt;value&gt;\n/admin_stock · /admin_stock_detail &lt;variant_id&gt;\n/admin_void_stock &lt;stock_id&gt; &lt;lý do&gt;\n/admin_tickets · /admin_promos · /admin_broadcast &lt;nội dung&gt;\n/admin_report [days] · /admin_orders_csv [days]\n/admin_block &lt;telegram_id&gt; &lt;lý do&gt; · /admin_unblock &lt;telegram_id&gt;\n/admin_recon · /admin_audit [action] · /admin_lookup &lt;telegram_id&gt;\n/admin_export · /admin_partners · /admin_google_create [email] · /admin_sheet_sync",
            "en": "Shop admin:\n/admin_categories · /admin_products [category_id]\n/admin_edit_category &lt;id&gt; name|sort|hide|show &lt;value&gt;\n/admin_edit_product &lt;id&gt; name|sort|hide|show &lt;value&gt;\n/admin_edit_variant &lt;id&gt; price|label|hide|show &lt;value&gt;\n/admin_stock · /admin_stock_detail &lt;variant_id&gt;\n/admin_void_stock &lt;stock_id&gt; &lt;reason&gt;\n/admin_tickets · /admin_promos · /admin_broadcast &lt;text&gt;\n/admin_report [days] · /admin_orders_csv [days]\n/admin_block &lt;telegram_id&gt; &lt;reason&gt; · /admin_unblock &lt;telegram_id&gt;\n/admin_recon · /admin_audit [action] · /admin_lookup &lt;telegram_id&gt;\n/admin_export · /admin_partners · /admin_google_create [email] · /admin_sheet_sync",
        },
        "report_shop": {
            "vi": "Báo cáo {days} ngày — {shop}\nDoanh thu: {revenue} (đơn đã thanh toán {orders})\nNạp ví: {topups} · Hoàn bảo hành: {refunds} · Giảm giá: {discounts}\nKhách: {customers} · Ticket mở: {tickets} · Kho: {stock}",
            "en": "Report {days} days — {shop}\nRevenue: {revenue} (paid orders {orders})\nTop-ups: {topups} · Warranty refunds: {refunds} · Discounts: {discounts}\nCustomers: {customers} · Open tickets: {tickets} · Stock: {stock}",
        },
        "report_platform_title": {
            "vi": "Báo cáo nền tảng {days} ngày:",
            "en": "Platform report {days} days:",
        },
        "report_platform_line": {
            "vi": "{shop}: doanh thu {revenue} · {orders} đơn",
            "en": "{shop}: revenue {revenue} · {orders} orders",
        },
        "ticket_order_ref": {"vi": " · đơn #{order}", "en": " · order #{order}"},
        "state_on": {"vi": "bật", "en": "on"},
        "state_off": {"vi": "tắt", "en": "off"},
        "growth_summary": {
            "vi": "Growth: referral {referral} {percent}%, tiers={tiers}, Stars {stars} ({price}/Star), thẻ/crypto tắt mặc định.",
            "en": "Growth: referral {referral} {percent}%, tiers={tiers}, Stars {stars} ({price}/Star), card/crypto off by default.",
        },
        "flash_created": {
            "vi": "Flash sale #{id}: biến thể {variant} giá {price}, {units} suất, kết thúc {ends}.",
            "en": "Flash sale #{id}: variant {variant} at {price}, {units} units, ends {ends}.",
        },
        "api_key_created": {
            "vi": "API key (chỉ hiện một lần, lưu ngay):\n<code>{key}</code>\nDùng header Authorization: Bearer &lt;key&gt; cho /api/v1/products, /api/v1/orders.",
            "en": "API key (shown once, save it now):\n<code>{key}</code>\nUse Authorization: Bearer &lt;key&gt; for /api/v1/products, /api/v1/orders.",
        },
        "webhook_created": {
            "vi": "Webhook #{id} cho order.paid/order.delivered.\nSecret ký HMAC (chỉ hiện một lần): <code>{secret}</code>",
            "en": "Webhook #{id} for order.paid/order.delivered.\nHMAC signing secret (shown once): <code>{secret}</code>",
        },
        "forecast_title": {
            "vi": "Dự báo nhập kho ({days} ngày gần nhất):",
            "en": "Restock forecast (last {days} days):",
        },
        "forecast_line": {
            "vi": "• {product} {variant}: bán {sold}, tồn {stock}, đủ ~{days_left} ngày, gợi ý nhập {reorder} ({urgency})",
            "en": "• {product} {variant}: sold {sold}, stock {stock}, ~{days_left} days left, suggested reorder {reorder} ({urgency})",
        },
        "forecast_revenue_7d": {
            "vi": "Doanh thu 7 ngày: {values}",
            "en": "Revenue last 7 days: {values}",
        },
        "vcb_direct_state": {
            "vi": "VCB trực tiếp đã {state} cho shop. Hãy xoá tin nhắn lệnh vừa gửi. Lưu ý: nền tảng phải bật VCB_DIRECT_ENABLED và xác nhận hằng số giao thức với ngân hàng thật trước khi đối soát trực tiếp chạy.",
            "en": "Direct VCB is now {state} for this shop. Delete the command message you just sent. Note: the platform must enable VCB_DIRECT_ENABLED and confirm protocol constants with the real bank before direct reconciliation runs.",
        },
        "vcb_direct_off_state": {"vi": "tắt (quay về GAS)", "en": "off (back to GAS)"},
        "order_delivered_notice": {"vi": "Đơn #{order} đã giao", "en": "Order #{order} delivered"},
        "stars_not_payable": {
            "vi": "Đơn không còn thanh toán được",
            "en": "Order is no longer payable",
        },
        "sheet_sync_done": {
            "vi": "Đã đồng bộ Google Sheets: {tabs} tab, {rows} dòng.",
            "en": "Google Sheets sync done: {tabs} tabs, {rows} rows.",
        },
        "sheet_sync_failed": {
            "vi": "Đồng bộ Google Sheets lỗi: {detail}",
            "en": "Google Sheets sync failed: {detail}",
        },
        "drive_backup_done": {
            "vi": "Đã sao lưu lên Google Drive: {name} (giữ {keep} bản).",
            "en": "Backed up to Google Drive: {name} (keeping {keep}).",
        },
        "usage_admin_sheet_sync": {
            "vi": "Cú pháp: /admin_sheet_sync [spreadsheet_id]",
            "en": "Usage: /admin_sheet_sync [spreadsheet_id]",
        },
        "google_workspace_created": {
            "vi": "Đã tạo Google Sheets + thư mục Drive cho shop.\nSheets: {sheet_url}\nDrive: {folder_url}",
            "en": "Created Google Sheets + Drive folder for the shop.\nSheets: {sheet_url}\nDrive: {folder_url}",
        },
        "google_workspace_existing": {
            "vi": "Shop đã có Google Sheets + thư mục Drive, không tạo trùng.\nSheets: {sheet_url}\nDrive: {folder_url}",
            "en": "The shop already has Google Sheets + a Drive folder; nothing duplicated.\nSheets: {sheet_url}\nDrive: {folder_url}",
        },
        "google_workspace_shared": {
            "vi": "Đã chia sẻ cả hai cho {email} (quyền chỉnh sửa).",
            "en": "Shared both with {email} (editor access).",
        },
        "usage_admin_google_create": {
            "vi": "Cú pháp: /admin_google_create [email_chia_sẻ] [force]",
            "en": "Usage: /admin_google_create [share_email] [force]",
        },
"plans_header": {"vi": "Gói dịch vụ:", "en": "Service plans:"},
        "plan_line": {
            "vi": "#{id} {name} — {price}/tháng — {state} — giới hạn: {limits}",
            "en": "#{id} {name} — {price}/month — {state} — limits: {limits}",
        },
        "plan_active": {"vi": "đang bật", "en": "active"},
        "plan_inactive": {"vi": "đã tắt", "en": "inactive"},
        "plans_seeded": {
            "vi": "Đã sẵn sàng {count} gói gợi ý (trial/starter/pro/business).",
            "en": "{count} suggested plans ready (trial/starter/pro/business).",
        },
        "plan_updated": {"vi": "Đã cập nhật gói #{id} {name}.", "en": "Plan #{id} {name} updated."},
        "shops_by_plan_header": {
            "vi": "Shop dùng gói #{plan}: {count}",
            "en": "Shops on plan #{plan}: {count}",
        },
        "shop_line": {
            "vi": "#{id} {slug} — {status} — hết hạn {expires}",
            "en": "#{id} {slug} — {status} — expires {expires}",
        },
        "expiring_header": {
            "vi": "Shop sắp hết hạn trong {days} ngày: {count}",
            "en": "Shops expiring within {days} days: {count}",
        },
        "shop_detail": {
            "vi": "Shop #{id} {slug} ({name})\nTrạng thái: {status}, mở bán: {open}\nGói: {plan}, hết hạn {expires}\nKhách: {customers}, thành viên: {members}\nBot: {bot}, thanh toán: {payment}",
            "en": "Shop #{id} {slug} ({name})\nStatus: {status}, open: {open}\nPlan: {plan}, expires {expires}\nCustomers: {customers}, members: {members}\nBot: {bot}, payment: {payment}",
        },
        "members_header": {"vi": "Thành viên shop:", "en": "Shop members:"},
        "member_line": {"vi": "{telegram_id} — {role}", "en": "{telegram_id} — {role}"},
        "member_added": {
            "vi": "Đã thêm/cập nhật thành viên {telegram_id} ({role}).",
            "en": "Member {telegram_id} added/updated ({role}).",
        },
        "member_removed": {
            "vi": "Đã gỡ thành viên {telegram_id}.",
            "en": "Member {telegram_id} removed.",
        },
        "customers_header": {"vi": "Khách hàng gần nhất:", "en": "Recent customers:"},
        "customer_line": {
            "vi": "#{id} {name} @{username} — {language}{blocked}",
            "en": "#{id} {name} @{username} — {language}{blocked}",
        },
        "customer_blocked_suffix": {"vi": " — đã chặn", "en": " — blocked"},
        "shop_config_summary": {
            "vi": "Cấu hình shop #{id}:\nBot: {bot}\nThanh toán VCB: {payment} (ngân hàng {bank}, tài khoản {account})\nGoogle Sheets/Drive: {google}\nAPI key đang bật: {api_keys}, webhook đang bật: {webhooks}",
            "en": "Shop #{id} config:\nBot: {bot}\nVCB payment: {payment} (bank {bank}, account {account})\nGoogle Sheets/Drive: {google}\nActive API keys: {api_keys}, active webhooks: {webhooks}",
        },
        "configured": {"vi": "đã cấu hình", "en": "configured"},
        "not_configured": {"vi": "chưa cấu hình", "en": "not configured"},
        "api_keys_header": {"vi": "API key của shop:", "en": "Shop API keys:"},
        "api_key_line": {
            "vi": "#{id} {name} {prefix}… — {state}",
            "en": "#{id} {name} {prefix}… — {state}",
        },
        "api_key_revoked": {"vi": "Đã thu hồi API key #{id}.", "en": "API key #{id} revoked."},
        "webhooks_header": {"vi": "Webhook của shop:", "en": "Shop webhooks:"},
        "webhook_line": {"vi": "#{id} {url} — {state}", "en": "#{id} {url} — {state}"},
        "webhook_disabled": {"vi": "Đã tắt webhook #{id}.", "en": "Webhook #{id} disabled."},
        "empty_list": {"vi": "(trống)", "en": "(empty)"},
        "usage_platform_plans": {
            "vi": "Cú pháp: /platform_plans | /platform_seed_plans | /platform_plan_edit &lt;plan_id&gt; price &lt;vnd&gt; | limit &lt;key&gt; &lt;value|none&gt; | feature &lt;name&gt; &lt;on|off&gt; | active &lt;on|off&gt;",
            "en": "Usage: /platform_plans | /platform_seed_plans | /platform_plan_edit &lt;plan_id&gt; price &lt;vnd&gt; | limit &lt;key&gt; &lt;value|none&gt; | feature &lt;name&gt; &lt;on|off&gt; | active &lt;on|off&gt;",
        },
        "usage_admin_members": {
            "vi": "Cú pháp: /admin_members | /admin_member_add &lt;telegram_id&gt; [owner|staff] | /admin_member_remove &lt;telegram_id&gt;",
            "en": "Usage: /admin_members | /admin_member_add &lt;telegram_id&gt; [owner|staff] | /admin_member_remove &lt;telegram_id&gt;",
        },
        "usage_admin_drive_backup": {
            "vi": "Cú pháp: /admin_drive_backup [folder_id]",
            "en": "Usage: /admin_drive_backup [folder_id]",
        },
    }
)

SUPPORTED_LANGUAGES = ("vi", "en")


def translate(key: str, language: str = "vi", **params: object) -> str:
    entry = STRINGS[key]
    text = entry.get(language, entry["vi"])
    return text.format(**params) if params else text
