"use strict";
const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const params = new URLSearchParams(location.search);
const shopId = params.get("shop_id") || "";
const initData = tg ? tg.initData : "";
const money = (v) => v.toLocaleString("vi-VN") + "đ";
const el = (id) => document.getElementById(id);

async function api(path, options) {
  const res = await fetch(path, Object.assign({}, options, {
    headers: Object.assign(
      { "X-Telegram-Init-Data": initData, "Content-Type": "application/json" },
      (options && options.headers) || {}),
  }));
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

async function buy(variantId) {
  el("message").textContent = "Đang xử lý…";
  try {
    const result = await api("/api/miniapp/orders", {
      method: "POST",
      body: JSON.stringify({
        shop_id: Number(shopId), variant_id: variantId, qty: 1,
        idempotency_key: "miniapp:" + Date.now() + ":" + Math.random(),
      }),
    });
    el("message").textContent =
      "Đơn #" + result.order_id + " (" + result.status + ")\n" +
      (result.contents || []).join("\n");
    load();
  } catch (err) {
    el("message").textContent = "Không mua được: " + err.message;
  }
}

async function load() {
  try {
    const data = await api("/api/miniapp/catalog?shop_id=" + encodeURIComponent(shopId));
    el("shop-name").textContent = data.shop.name;
    el("wallet").textContent = "Ví: " + money(data.wallet_balance_vnd);
    el("loyalty").textContent = data.loyalty.tier_name
      ? "Hạng " + data.loyalty.tier_name + " · giảm " + data.loyalty.discount_percent + "%"
      : "";
    const flash = {};
    (data.flash_sales || []).forEach((f) => { flash[f.variant_id] = f; });
    const main = el("products");
    main.innerHTML = "";
    if (!data.products.length) main.textContent = "Shop chưa có sản phẩm.";
    data.products.forEach((product) => {
      const box = document.createElement("section");
      box.className = "product";
      const title = document.createElement("h2");
      title.textContent = product.name;
      box.appendChild(title);
      product.variants.forEach((variant) => {
        const row = document.createElement("div");
        row.className = "variant";
        const sale = flash[variant.id];
        const price = sale ? sale.sale_price_vnd : variant.price_vnd;
        const stock = variant.available_stock === null
          ? "giao tay" : "còn " + variant.available_stock;
        const label = document.createElement("span");
        label.textContent = [variant.duration_label, variant.label]
          .filter(Boolean).join(" ") + " · " + money(price) + " · " + stock;
        if (sale) {
          const tag = document.createElement("span");
          tag.className = "flash";
          tag.textContent = " FLASH còn " + sale.remaining_units + " suất";
          label.appendChild(tag);
        }
        const button = document.createElement("button");
        button.textContent = "Mua bằng ví";
        button.disabled = variant.available_stock === 0;
        button.onclick = () => buy(variant.id);
        row.appendChild(label);
        row.appendChild(button);
        box.appendChild(row);
      });
      main.appendChild(box);
    });
  } catch (err) {
    el("products").textContent = "Không tải được cửa hàng: " + err.message;
  }
}
load();
