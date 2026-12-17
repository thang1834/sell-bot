"use strict";
const I18N = {
  vi: {
    store: "Cửa hàng", loading: "Đang tải…", processing: "Đang xử lý…",
    wallet: "Ví: ", tier: "Hạng ", discount: " · giảm ",
    noProducts: "Shop chưa có sản phẩm.", manual: "giao tay", left: "còn ",
    flash: " FLASH còn ", units: " suất", buy: "Mua bằng ví",
    order: "Đơn #", buyFailed: "Không mua được: ", loadFailed: "Không tải được cửa hàng: ",
  },
  en: {
    store: "Store", loading: "Loading…", processing: "Processing…",
    wallet: "Wallet: ", tier: "Tier ", discount: " · ",
    noProducts: "This shop has no products yet.", manual: "manual delivery", left: "left ",
    flash: " FLASH ", units: " left", buy: "Buy with wallet",
    order: "Order #", buyFailed: "Could not buy: ", loadFailed: "Could not load the store: ",
  },
};
const tgUser = window.Telegram && window.Telegram.WebApp
  ? window.Telegram.WebApp.initDataUnsafe.user : null;
const lang = tgUser && String(tgUser.language_code || "").startsWith("en") ? "en" : "vi";
const t = I18N[lang];
document.documentElement.lang = lang;
document.title = t.store;
const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const params = new URLSearchParams(location.search);
const shopId = params.get("shop_id") || "";
const initData = tg ? tg.initData : "";
const money = (v) => v.toLocaleString(lang === "en" ? "en-US" : "vi-VN") + "đ";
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
  el("message").textContent = t.processing;
  try {
    const result = await api("/api/miniapp/orders", {
      method: "POST",
      body: JSON.stringify({
        shop_id: Number(shopId), variant_id: variantId, qty: 1,
        idempotency_key: "miniapp:" + Date.now() + ":" + Math.random(),
      }),
    });
    el("message").textContent =
      t.order + result.order_id + " (" + result.status + ")\n" +
      (result.contents || []).join("\n");
    el("products").innerHTML = "<p>" + t.loading + "</p>";
load();
  } catch (err) {
    el("message").textContent = t.buyFailed + err.message;
  }
}

async function load() {
  try {
    const data = await api("/api/miniapp/catalog?shop_id=" + encodeURIComponent(shopId));
    el("shop-name").textContent = data.shop.name;
    el("wallet").textContent = t.wallet + money(data.wallet_balance_vnd);
    el("loyalty").textContent = data.loyalty.tier_name
      ? t.tier + data.loyalty.tier_name + t.discount + data.loyalty.discount_percent + "%"
      : "";
    const flash = {};
    (data.flash_sales || []).forEach((f) => { flash[f.variant_id] = f; });
    const main = el("products");
    main.innerHTML = "";
    if (!data.products.length) main.textContent = t.noProducts;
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
          ? t.manual : t.left + variant.available_stock;
        const label = document.createElement("span");
        label.textContent = [variant.duration_label, variant.label]
          .filter(Boolean).join(" ") + " · " + money(price) + " · " + stock;
        if (sale) {
          const tag = document.createElement("span");
          tag.className = "flash";
          tag.textContent = t.flash + sale.remaining_units + t.units;
          label.appendChild(tag);
        }
        const button = document.createElement("button");
        button.textContent = t.buy;
        button.disabled = variant.available_stock === 0;
        button.onclick = () => buy(variant.id);
        row.appendChild(label);
        row.appendChild(button);
        box.appendChild(row);
      });
      main.appendChild(box);
    });
  } catch (err) {
    el("products").textContent = t.loadFailed + err.message;
  }
}
el("products").innerHTML = "<p>" + t.loading + "</p>";
load();
