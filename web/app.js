const ORDER_STATUS_TEXT = {
  pending: "Waiting for shop confirmation",
  confirmed: "Confirmed — your order is being prepared",
  rejected: "Rejected — the shop could not accept this order",
};

const STATUS_META = {
  pending: { label: "Waiting for confirmation", className: "badge-pending" },
  confirmed: { label: "Confirmed", className: "badge-ok" },
  rejected: { label: "Rejected", className: "badge-out" },
};

const CART_STORAGE_KEY = "shop_cart";
const MAX_QTY_PER_ITEM = 99;
const ORDER_POLL_MS = 5000;
const SESSION_EXPIRED_MESSAGE =
  "Your Telegram session expired. Close and reopen the Shop from Telegram, then try again.";

const tg =
  window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;

const state = {
  products: [],
  query: "",
  category: "all",
  cart: new Map(),
  order: null,
  inTelegram: false,
  view: "shop",
  session: null,
  orders: [],
  ordersCount: 0,
  ordersLoaded: false,
};

const catalogEl = document.getElementById("catalog");
const statusEl = document.getElementById("status");
const searchEl = document.getElementById("search");
const categoriesEl = document.getElementById("categories");

const headerSubtitle = document.getElementById("header-subtitle");
const shopTabs = document.getElementById("shop-tabs");
const tabShop = document.getElementById("tab-shop");
const tabOrders = document.getElementById("tab-orders");
const ordersCount = document.getElementById("orders-count");
const authBanner = document.getElementById("auth-banner");
const authBannerText = document.getElementById("auth-banner-text");
const authRetry = document.getElementById("auth-retry");
const shopView = document.getElementById("shop-view");
const ordersView = document.getElementById("orders-view");
const ordersStatusEl = document.getElementById("orders-status");
const ordersRefresh = document.getElementById("orders-refresh");
const ordersList = document.getElementById("orders-list");

const cartToggle = document.getElementById("cart-toggle");
const cartCount = document.getElementById("cart-count");
const cartBackdrop = document.getElementById("cart-backdrop");
const cartPanel = document.getElementById("cart-panel");
const cartClose = document.getElementById("cart-close");
const cartEmpty = document.getElementById("cart-empty");
const cartItems = document.getElementById("cart-items");
const cartSummary = document.getElementById("cart-summary");
const cartTotal = document.getElementById("cart-total");
const checkoutForm = document.getElementById("checkout-form");
const checkoutIdentity = document.getElementById("checkout-identity");
const checkoutError = document.getElementById("checkout-error");
const nameInput = document.getElementById("customer-name");
const phoneInput = document.getElementById("customer-phone");
const addressInput = document.getElementById("customer-address");
const placeOrderButton = document.getElementById("place-order");
const orderResult = document.getElementById("order-result");
const orderResultText = document.getElementById("order-result-text");
const orderStatusEl = document.getElementById("order-status");
const orderViewOrders = document.getElementById("order-view-orders");
const orderNewButton = document.getElementById("order-new");

const addButtons = new Map();
let pollTimer = null;
let backButtonVisible = false;

const currency = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

function isImageUrl(url) {
  return /^https?:\/\//i.test(String(url || "").trim());
}

// ---- Icons -----------------------------------------------------------------

function iconSpan(name, { size = 18, className = "" } = {}) {
  const span = document.createElement("span");
  span.className = className ? `icon ${className}` : "icon";
  span.setAttribute("aria-hidden", "true");
  if (window.ShopIcons) span.innerHTML = window.ShopIcons.svg(name, size);
  return span;
}

// ---- Telegram Mini App helpers ---------------------------------------------

function inTelegramApp() {
  return Boolean(tg && String(tg.initData || "").trim());
}

function telegramTheme() {
  return tg && String(tg.colorScheme || "").toLowerCase() === "dark"
    ? "dark"
    : "light";
}

function applyTheme() {
  document.documentElement.dataset.theme = telegramTheme();
}

function syncBackButton() {
  if (!tg || !tg.BackButton || typeof tg.BackButton !== "object") return;
  const shouldShow =
    state.inTelegram && (!cartPanel.hidden || state.view === "orders");
  if (shouldShow === backButtonVisible) return;
  backButtonVisible = shouldShow;
  try {
    if (shouldShow) tg.BackButton.show();
    else tg.BackButton.hide();
  } catch (err) {
    // BackButton is optional; ignore client incompatibilities.
  }
}

function handleBackButton() {
  if (!cartPanel.hidden) {
    closeCart();
  } else if (state.view === "orders") {
    switchView("shop");
  }
}

function initTelegramUI() {
  if (!tg) return;
  try {
    if (typeof tg.ready === "function") tg.ready();
    if (typeof tg.expand === "function") tg.expand();
  } catch (err) {
    // Ignore client incompatibilities.
  }
  applyTheme();
  if (typeof tg.onEvent === "function") {
    tg.onEvent("themeChanged", applyTheme);
    tg.onEvent("backButtonClicked", handleBackButton);
  }
  state.inTelegram = inTelegramApp();
  if (!state.inTelegram) return;

  shopTabs.hidden = false;
  tabShop.addEventListener("click", () => switchView("shop"));
  tabOrders.addEventListener("click", () => switchView("orders"));
  ordersRefresh.addEventListener("click", () => loadOrders());
  authRetry.addEventListener("click", () => {
    loadSession();
    if (state.view === "orders") loadOrders();
  });
  renderOrdersCount();
  loadSession();
}

function shopFetch(path, options = {}) {
  const headers = Object.assign({}, options.headers || {}, {
    "X-Telegram-Init-Data": String((tg && tg.initData) || ""),
  });
  return fetch(path, Object.assign({}, options, { headers }));
}

// ---- Session / profile -----------------------------------------------------

function showAuthBanner(message) {
  authBannerText.textContent = message;
  authBanner.hidden = false;
}

function hideAuthBanner() {
  authBanner.hidden = true;
  authBannerText.textContent = "";
}

function applyTelegramIdentity() {
  const session = state.session || {};
  const user = session.user || {};
  const profile = session.profile || {};
  const first = String(user.first_name || "").trim();
  if (first) {
    headerSubtitle.textContent =
      `Hi, ${first}! Products, prices and stock — live from the shop.`;
  }
  const displayName = String(
    profile.name || [user.first_name, user.last_name].filter(Boolean).join(" ")
  ).trim();
  if (displayName) {
    checkoutIdentity.textContent =
      `Ordering as ${displayName}. This order will appear in My orders.`;
    checkoutIdentity.hidden = false;
  }
}

function prefillCheckout() {
  const profile = (state.session && state.session.profile) || {};
  if (!nameInput.value.trim() && profile.name) nameInput.value = profile.name;
  if (!phoneInput.value.trim() && profile.phone) phoneInput.value = profile.phone;
  if (!addressInput.value.trim() && profile.address) addressInput.value = profile.address;
}

async function loadSession() {
  if (!state.inTelegram) return;
  hideAuthBanner();
  try {
    const res = await shopFetch("/api/shop/session");
    if (res.status === 401 || res.status === 403) {
      state.session = null;
      showAuthBanner(
        "Your Telegram session could not be verified. Close and reopen the Shop from Telegram, or tap Retry."
      );
      return;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.session = data;
    state.ordersCount = Number(data.orders_count) || 0;
    applyTelegramIdentity();
    prefillCheckout();
    renderOrdersCount();
  } catch (err) {
    console.error("Failed to load shop session:", err);
    showAuthBanner(
      "Could not connect to the shop. Check your connection and try again."
    );
  }
}

function renderOrdersCount() {
  const count = Number(state.ordersCount) || 0;
  ordersCount.textContent = String(count);
  ordersCount.hidden = count <= 0;
}

// ---- Catalog ---------------------------------------------------------------

function setStatus(text, { error = false } = {}) {
  statusEl.replaceChildren();
  statusEl.classList.toggle("error", error);
  statusEl.append(document.createTextNode(text));
  if (error) {
    const retry = document.createElement("button");
    retry.type = "button";
    retry.append(
      iconSpan("refresh-2", { size: 14 }),
      document.createTextNode("Retry")
    );
    retry.addEventListener("click", loadProducts);
    statusEl.append(retry);
  }
}

function placeholder() {
  const el = document.createElement("div");
  el.className = "card-placeholder";
  el.setAttribute("aria-hidden", "true");
  el.append(iconSpan("box", { size: 44 }));
  return el;
}

function stockBadge(available) {
  const badge = document.createElement("span");
  if (available <= 0) {
    badge.className = "badge badge-out";
    badge.textContent = "Out of stock";
  } else if (available <= 2) {
    badge.className = "badge badge-low";
    badge.textContent = `Only ${available} left`;
  } else {
    badge.className = "badge badge-stock";
    badge.textContent = `In stock: ${available}`;
  }
  return badge;
}

function renderCard(product) {
  const card = document.createElement("article");
  card.className = "card";

  const media = document.createElement("div");
  media.className = "card-media";
  if (isImageUrl(product.image_url)) {
    const img = document.createElement("img");
    img.src = product.image_url;
    img.alt = product.name || product.product_id;
    img.loading = "lazy";
    img.addEventListener("error", () => media.replaceChildren(placeholder()));
    media.append(img);
  } else {
    media.append(placeholder());
  }

  const body = document.createElement("div");
  body.className = "card-body";

  const titleRow = document.createElement("div");
  titleRow.className = "card-title-row";
  const name = document.createElement("h2");
  name.className = "card-name";
  name.textContent = product.name || product.product_id;
  const id = document.createElement("span");
  id.className = "card-id";
  id.textContent = `#${product.product_id}`;
  titleRow.append(name, id);

  const meta = document.createElement("div");
  meta.className = "card-meta";
  if (product.category) {
    const category = document.createElement("span");
    category.className = "badge badge-category";
    category.textContent = product.category;
    meta.append(category);
  }
  meta.append(stockBadge(availableOf(product)));

  body.append(titleRow, meta);

  if (product.description) {
    const desc = document.createElement("p");
    desc.className = "card-desc";
    desc.textContent = product.description;
    body.append(desc);
  }

  const price = document.createElement("p");
  price.className = "card-price";
  price.textContent = currency.format(Number(product.price) || 0);
  body.append(price);

  const actions = document.createElement("div");
  actions.className = "card-actions";
  const addButton = document.createElement("button");
  addButton.type = "button";
  addButton.className = "add-to-cart";
  addButton.addEventListener("click", () => addToCart(product.product_id));
  addButtons.set(product.product_id, addButton);
  actions.append(addButton);
  body.append(actions);

  card.append(media, body);
  return card;
}

function matches(product) {
  if (state.category !== "all" && String(product.category || "").toLowerCase() !== state.category) {
    return false;
  }
  const query = state.query.trim().toLowerCase();
  if (!query) return true;
  return [product.product_id, product.name, product.category, product.description]
    .join(" ")
    .toLowerCase()
    .includes(query);
}

function renderCategories() {
  const categories = [
    ...new Set(
      state.products
        .map((p) => String(p.category || "").trim().toLowerCase())
        .filter(Boolean)
    ),
  ].sort();
  const values = ["all", ...categories];
  if (!values.includes(state.category)) state.category = "all";

  categoriesEl.replaceChildren(
    ...values.map((value) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip" + (state.category === value ? " active" : "");
      chip.textContent = value === "all" ? "All" : value;
      chip.setAttribute("aria-pressed", String(state.category === value));
      chip.addEventListener("click", () => {
        state.category = value;
        renderCategories();
        render();
      });
      return chip;
    })
  );
}

function render() {
  addButtons.clear();
  const visible = state.products.filter(matches);
  catalogEl.replaceChildren(...visible.map(renderCard));
  if (!state.products.length) {
    setStatus("No products in the catalog yet.");
  } else if (!visible.length) {
    setStatus("No products match your search.");
  } else {
    setStatus(`${visible.length} product${visible.length === 1 ? "" : "s"}`);
  }
  syncAddButtons();
}

// ---- Order history (Mini App) ----------------------------------------------

function formatOrderDate(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function renderMessageCard(iconName, text, options = {}) {
  const card = document.createElement("div");
  card.className = "message-card" + (options.error ? " error" : "");
  card.append(iconSpan(iconName, { size: 28 }));
  const textEl = document.createElement("p");
  textEl.className = "message-card-text";
  textEl.textContent = text;
  card.append(textEl);
  if (options.actionLabel && typeof options.onAction === "function") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary-button";
    button.append(
      iconSpan("refresh-2", { size: 16 }),
      document.createTextNode(options.actionLabel)
    );
    button.addEventListener("click", options.onAction);
    card.append(button);
  }
  return card;
}

function renderOrderCard(order) {
  const card = document.createElement("article");
  card.className = "order-card";

  const head = document.createElement("div");
  head.className = "order-card-head";
  const id = document.createElement("span");
  id.className = "order-card-id";
  id.textContent = `Order #${order.order_id}`;
  const badges = document.createElement("div");
  badges.className = "order-card-badges";

  const status = String(order.status || "pending").toLowerCase();
  const statusMeta = STATUS_META[status] || {
    label: status,
    className: "badge-pending",
  };
  const statusBadge = document.createElement("span");
  statusBadge.className = `badge ${statusMeta.className}`;
  statusBadge.textContent = statusMeta.label;
  badges.append(statusBadge);

  if (status === "confirmed") {
    const paid = String(order.payment_status || "unpaid").toLowerCase() === "paid";
    const payBadge = document.createElement("span");
    payBadge.className = `badge ${paid ? "badge-ok" : "badge-low"}`;
    payBadge.textContent = paid ? "Paid" : "Unpaid";
    badges.append(payBadge);
  }
  head.append(id, badges);
  card.append(head);

  const dateText = formatOrderDate(order.created_at);
  if (dateText) {
    const date = document.createElement("p");
    date.className = "order-card-date";
    date.textContent = dateText;
    card.append(date);
  }

  const items = Array.isArray(order.items) ? order.items : [];
  if (items.length) {
    const ul = document.createElement("ul");
    ul.className = "order-card-items";
    for (const item of items) {
      const li = document.createElement("li");
      const name = document.createElement("span");
      name.className = "order-item-name";
      const qty = Number(item.qty) || 1;
      const itemName = String(
        item.name || (item.product_id ? `Product ${item.product_id}` : "Item")
      );
      name.textContent = `${itemName} × ${qty}`;
      const price = document.createElement("span");
      price.className = "order-item-price";
      const subtotal =
        item.subtotal != null
          ? Number(item.subtotal)
          : (Number(item.unit_price) || 0) * qty;
      price.textContent = currency.format(Number(subtotal) || 0);
      li.append(name, price);
      ul.append(li);
    }
    card.append(ul);
  }

  const totalRow = document.createElement("div");
  totalRow.className = "order-card-total";
  const totalLabel = document.createElement("span");
  totalLabel.textContent = "Total";
  const totalValue = document.createElement("strong");
  totalValue.textContent = currency.format(Number(order.total) || 0);
  totalRow.append(totalLabel, totalValue);
  card.append(totalRow);

  return card;
}

function ordersErrorState(message, { retry = false } = {}) {
  ordersStatusEl.textContent = "";
  ordersStatusEl.classList.remove("error");
  ordersList.replaceChildren(
    renderMessageCard(
      "danger",
      message,
      retry
        ? { error: true, actionLabel: "Try again", onAction: () => loadOrders() }
        : { error: true }
    )
  );
}

function renderOrders() {
  const orders = state.orders || [];
  ordersStatusEl.classList.remove("error");
  if (!orders.length) {
    ordersStatusEl.textContent = "No orders yet";
    ordersList.replaceChildren(
      renderMessageCard(
        "box",
        "Orders you place from this Telegram account will appear here."
      )
    );
    return;
  }
  ordersStatusEl.textContent = `${orders.length} order${orders.length === 1 ? "" : "s"}`;
  ordersList.replaceChildren(...orders.map(renderOrderCard));
}

async function loadOrders({ silent = false } = {}) {
  if (!state.inTelegram) return;
  if (!silent) {
    ordersStatusEl.classList.remove("error");
    ordersStatusEl.textContent = "Loading your orders…";
  }
  ordersRefresh.disabled = true;
  try {
    const res = await shopFetch("/api/shop/orders");
    if (res.status === 401 || res.status === 403) {
      if (silent) return;
      ordersErrorState(
        "Your Telegram session could not be verified. Close and reopen the Shop from Telegram to see your orders."
      );
      return;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const orders = Array.isArray(data.orders) ? data.orders : [];
    state.orders = orders;
    state.ordersCount = Number.isFinite(Number(data.count))
      ? Number(data.count)
      : orders.length;
    state.ordersLoaded = true;
    renderOrdersCount();
    renderOrders();
  } catch (err) {
    console.error("Failed to load orders:", err);
    if (silent) return;
    ordersErrorState("Could not load your orders. Please try again.", {
      retry: true,
    });
  } finally {
    ordersRefresh.disabled = false;
  }
}

function switchView(view) {
  const next = view === "orders" ? "orders" : "shop";
  state.view = next;
  const isOrders = next === "orders";
  shopView.hidden = isOrders;
  ordersView.hidden = !isOrders;
  tabShop.classList.toggle("active", !isOrders);
  tabOrders.classList.toggle("active", isOrders);
  tabShop.setAttribute("aria-selected", String(!isOrders));
  tabOrders.setAttribute("aria-selected", String(isOrders));
  syncBackButton();
  if (isOrders) loadOrders();
}

// ---- Cart ----------------------------------------------------------------

function findProduct(productId) {
  return state.products.find((p) => p.product_id === productId);
}

function availableOf(product) {
  const value = Number(product && product.available);
  return Number.isFinite(value) ? Math.max(0, Math.trunc(value)) : 0;
}

function loadCart() {
  state.cart = new Map();
  try {
    const raw = localStorage.getItem(CART_STORAGE_KEY);
    if (!raw) return;
    const data = JSON.parse(raw);
    if (!Array.isArray(data)) return;
    for (const entry of data) {
      const id = String((entry && entry.product_id) || "").trim();
      const qty = Number(entry && entry.qty);
      if (id && Number.isInteger(qty) && qty > 0) state.cart.set(id, qty);
    }
  } catch (err) {
    state.cart = new Map();
  }
}

function saveCart() {
  try {
    const data = [...state.cart.entries()].map(([product_id, qty]) => ({ product_id, qty }));
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(data));
  } catch (err) {
    // Storage unavailable (e.g. private mode): the cart still works for this page.
  }
}

function clampCart() {
  let changed = false;
  for (const [id, qty] of [...state.cart.entries()]) {
    const product = findProduct(id);
    const available = availableOf(product);
    if (!product || available <= 0) {
      state.cart.delete(id);
      changed = true;
    } else if (qty > available) {
      state.cart.set(id, available);
      changed = true;
    }
  }
  if (changed) saveCart();
}

function cartEntries() {
  const entries = [];
  for (const product of state.products) {
    const qty = state.cart.get(product.product_id) || 0;
    if (qty > 0) entries.push({ product, qty });
  }
  return entries;
}

function cartTotalQty() {
  return cartEntries().reduce((sum, entry) => sum + entry.qty, 0);
}

function cartTotalPrice() {
  return cartEntries().reduce(
    (sum, entry) => sum + (Number(entry.product.price) || 0) * entry.qty,
    0
  );
}

function setCartQty(productId, qty) {
  const product = findProduct(productId);
  const available = Math.min(availableOf(product), MAX_QTY_PER_ITEM);
  const next = Math.min(Math.max(0, Math.trunc(qty)), available);
  if (!product || next <= 0) state.cart.delete(productId);
  else state.cart.set(productId, next);
  saveCart();
  syncAddButtons();
  renderCart();
}

function addToCart(productId) {
  setCartQty(productId, (state.cart.get(productId) || 0) + 1);
}

function syncAddButtons() {
  for (const product of state.products) {
    const button = addButtons.get(product.product_id);
    if (!button) continue;
    const available = Math.min(availableOf(product), MAX_QTY_PER_ITEM);
    const inCart = state.cart.get(product.product_id) || 0;
    if (available <= 0) {
      button.disabled = true;
      button.textContent = "Out of stock";
    } else if (inCart >= available) {
      button.disabled = true;
      button.textContent = `All ${available} in cart`;
    } else {
      button.disabled = false;
      button.textContent = "Add to cart";
    }
  }
}

function qtyButton(label, disabled, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "qty-button";
  button.textContent = label;
  button.disabled = disabled;
  button.addEventListener("click", onClick);
  return button;
}

function renderCartItem({ product, qty }) {
  const li = document.createElement("li");
  li.className = "cart-item";

  const name = document.createElement("p");
  name.className = "cart-item-name";
  name.textContent = product.name || product.product_id;

  const price = document.createElement("p");
  price.className = "cart-item-price";
  const unit = Number(product.price) || 0;
  price.textContent = `${currency.format(unit)} each · ${currency.format(unit * qty)}`;

  const controls = document.createElement("div");
  controls.className = "cart-item-controls";
  const available = Math.min(availableOf(product), MAX_QTY_PER_ITEM);
  const minus = qtyButton("−", qty <= 0, () => setCartQty(product.product_id, qty - 1));
  minus.setAttribute("aria-label", `Decrease ${product.name || product.product_id}`);
  const count = document.createElement("span");
  count.className = "cart-qty";
  count.textContent = String(qty);
  const plus = qtyButton("+", qty >= available, () => setCartQty(product.product_id, qty + 1));
  plus.setAttribute("aria-label", `Increase ${product.name || product.product_id}`);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "remove-item";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => setCartQty(product.product_id, 0));
  controls.append(minus, count, plus, remove);

  li.append(name, price, controls);
  return li;
}

function renderOrderResult() {
  const order = state.order;
  if (!order) return;
  const status = String(order.status || "pending").toLowerCase();
  orderResultText.textContent =
    `Order #${order.order_id} — total ${currency.format(Number(order.total) || 0)}. ` +
    "The shop will contact you to confirm delivery.";
  orderStatusEl.textContent = ORDER_STATUS_TEXT[status] || status;
  orderStatusEl.className = `order-status order-status-${status}`;
  orderViewOrders.hidden = !state.inTelegram;
}

function renderCart() {
  const entries = cartEntries();
  const count = cartTotalQty();
  cartCount.textContent = String(count);
  cartCount.hidden = count === 0;

  if (state.order) {
    cartEmpty.hidden = true;
    cartItems.hidden = true;
    cartSummary.hidden = true;
    checkoutForm.hidden = true;
    orderResult.hidden = false;
    renderOrderResult();
    return;
  }

  orderResult.hidden = true;
  cartEmpty.hidden = entries.length > 0;
  cartItems.hidden = entries.length === 0;
  cartSummary.hidden = entries.length === 0;
  checkoutForm.hidden = entries.length === 0;

  cartItems.replaceChildren(...entries.map(renderCartItem));
  cartTotal.textContent = currency.format(cartTotalPrice());
}

function openCart() {
  cartPanel.hidden = false;
  cartBackdrop.hidden = false;
  cartToggle.setAttribute("aria-expanded", "true");
  if (state.inTelegram) prefillCheckout();
  syncBackButton();
}

function closeCart() {
  cartPanel.hidden = true;
  cartBackdrop.hidden = true;
  cartToggle.setAttribute("aria-expanded", "false");
  syncBackButton();
}

function showCheckoutError(message) {
  checkoutError.textContent = message;
  checkoutError.hidden = false;
}

function hideCheckoutError() {
  checkoutError.textContent = "";
  checkoutError.hidden = true;
}

// ---- Order status polling --------------------------------------------------

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startPolling(orderId) {
  stopPolling();
  pollTimer = setInterval(async () => {
    if (!state.order || state.order.order_id !== orderId) {
      stopPolling();
      return;
    }
    try {
      const res = await fetch(`/api/orders/${encodeURIComponent(orderId)}`);
      if (!res.ok) return;
      const data = await res.json();
      const status = String(data.status || "").toLowerCase();
      if (!status || status === state.order.status) return;
      state.order.status = status;
      renderOrderResult();
      if (state.inTelegram && state.ordersLoaded) loadOrders({ silent: true });
      if (status !== "pending") {
        stopPolling();
        loadProducts();
      }
    } catch (err) {
      // Network hiccup: keep polling until the order leaves pending.
    }
  }, ORDER_POLL_MS);
}

async function placeOrder(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  const entries = cartEntries();
  if (!entries.length) {
    showCheckoutError("Your cart is empty.");
    return;
  }

  const payload = {
    name: nameInput.value.trim(),
    phone: phoneInput.value.trim(),
    address: addressInput.value.trim(),
    items: entries.map(({ product, qty }) => ({ product_id: product.product_id, qty })),
  };
  if (!payload.name) return showCheckoutError("Please enter your name.");
  if (!payload.phone) return showCheckoutError("Please enter your phone number.");
  if (!payload.address) return showCheckoutError("Please enter your delivery address.");

  hideCheckoutError();
  placeOrderButton.disabled = true;
  placeOrderButton.textContent = "Placing order…";
  try {
    const requestInit = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    };
    const res = state.inTelegram
      ? await shopFetch("/api/shop/orders", requestInit)
      : await fetch("/api/orders", requestInit);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (state.inTelegram && (res.status === 401 || res.status === 403)) {
        throw new Error(SESSION_EXPIRED_MESSAGE);
      }
      const detail = typeof data.detail === "string" ? data.detail : "";
      throw new Error(detail || "Could not place the order. Please try again.");
    }
    state.order = data.order;
    state.cart = new Map();
    saveCart();
    cartItems.replaceChildren();
    if (state.inTelegram) {
      state.ordersCount = (Number(state.ordersCount) || 0) + 1;
      renderOrdersCount();
    }
    renderCart();
    syncAddButtons();
    startPolling(state.order.order_id);
    loadProducts();
  } catch (err) {
    showCheckoutError(err && err.message ? err.message : "Could not place the order.");
  } finally {
    placeOrderButton.disabled = false;
    placeOrderButton.textContent = "Place order";
  }
}

function resetOrder() {
  stopPolling();
  state.order = null;
  renderCart();
  closeCart();
}

// ---- Catalog loading -------------------------------------------------------

async function loadProducts() {
  setStatus("Loading catalog…");
  catalogEl.replaceChildren();
  try {
    const res = await fetch("/api/products");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.products = Array.isArray(data.products) ? data.products : [];
    clampCart();
    renderCategories();
    render();
    renderCart();
  } catch (err) {
    console.error("Failed to load products:", err);
    setStatus("Could not load the catalog. Please try again.", { error: true });
  }
}

searchEl.addEventListener("input", () => {
  state.query = searchEl.value;
  render();
});

cartToggle.addEventListener("click", openCart);
cartClose.addEventListener("click", closeCart);
cartBackdrop.addEventListener("click", closeCart);
checkoutForm.addEventListener("submit", placeOrder);
orderViewOrders.addEventListener("click", () => {
  closeCart();
  switchView("orders");
});
orderNewButton.addEventListener("click", resetOrder);

if (window.ShopIcons) window.ShopIcons.hydrate(document);
loadCart();
renderCart();
initTelegramUI();
loadProducts();
