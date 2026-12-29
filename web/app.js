"use strict";

const core = window.ShopCore;

const CART_STORAGE_KEY = "shop_cart";
const MAX_QTY_PER_ITEM = 99;
const ORDER_POLL_MS = 5000;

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
  ordersLoading: false,
  loadingCatalog: false,
  catalogLoaded: false,
  catalogError: false,
  refreshingCatalog: false,
  refreshError: false,
  authError: "",
  checkoutError: "",
};

const catalogEl = document.getElementById("catalog");
const statusEl = document.getElementById("status");
const searchEl = document.getElementById("search");
const searchClear = document.getElementById("search-clear");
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
let lastFocusedBeforeCart = null;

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
  state.authError = message;
  authBannerText.textContent = message;
  authBanner.hidden = false;
}

function hideAuthBanner() {
  state.authError = "";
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
  } else {
    checkoutIdentity.hidden = true;
    checkoutIdentity.textContent = "";
  }
}

function prefillCheckout() {
  const profile = (state.session && state.session.profile) || {};
  if (!nameInput.value.trim() && profile.name) nameInput.value = profile.name;
  if (!phoneInput.value.trim() && profile.phone) phoneInput.value = profile.phone;
  if (!addressInput.value.trim() && profile.address) {
    addressInput.value = profile.address;
  }
}

async function loadSession() {
  if (!state.inTelegram) return;
  hideAuthBanner();
  authRetry.disabled = true;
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
  } finally {
    authRetry.disabled = false;
  }
}

function renderOrdersCount() {
  const count = Number(state.ordersCount) || 0;
  ordersCount.textContent = String(count);
  ordersCount.hidden = count <= 0;
}

// ---- Catalog ---------------------------------------------------------------

function setStatus(text, { error = false, retry = false } = {}) {
  statusEl.replaceChildren();
  statusEl.classList.toggle("error", error);
  statusEl.append(document.createTextNode(text));
  if (retry) {
    const button = document.createElement("button");
    button.type = "button";
    button.append(
      iconSpan("refresh-2", { size: 14 }),
      document.createTextNode("Retry")
    );
    button.addEventListener("click", loadProducts);
    statusEl.append(button);
  }
}

function renderStateCard(iconName, title, hint, options = {}) {
  const card = document.createElement("div");
  card.className = "message-card catalog-state" + (options.error ? " error" : "");
  if (options.role) card.setAttribute("role", options.role);
  card.append(iconSpan(iconName, { size: 36 }));
  const body = document.createElement("div");
  body.className = "message-card-body";
  if (title) {
    const titleEl = document.createElement("p");
    titleEl.className = "message-card-title";
    titleEl.textContent = title;
    body.append(titleEl);
  }
  if (hint) {
    const hintEl = document.createElement("p");
    hintEl.className = "message-card-text";
    hintEl.textContent = hint;
    body.append(hintEl);
  }
  if (body.childNodes.length) card.append(body);
  if (options.actionLabel && typeof options.onAction === "function") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary-button";
    button.append(
      iconSpan(options.actionIcon || "refresh-2", { size: 16 }),
      document.createTextNode(options.actionLabel)
    );
    button.addEventListener("click", options.onAction);
    card.append(button);
  }
  return card;
}

function renderSkeletons() {
  const cards = [];
  for (let i = 0; i < 6; i += 1) {
    const card = document.createElement("div");
    card.className = "skeleton-card";
    card.setAttribute("aria-hidden", "true");
    const media = document.createElement("div");
    media.className = "skeleton-media";
    const body = document.createElement("div");
    body.className = "skeleton-body";
    for (const width of ["w-70", "w-40", "w-55"]) {
      const line = document.createElement("div");
      line.className = `skeleton-line ${width}`;
      body.append(line);
    }
    card.append(media, body);
    cards.push(card);
  }
  catalogEl.replaceChildren(...cards);
}

function showCatalogLoading() {
  setStatus("Loading catalog…");
  catalogEl.setAttribute("aria-busy", "true");
  renderSkeletons();
}

function showCatalogError() {
  setStatus("");
  catalogEl.replaceChildren(
    renderStateCard(
      "danger",
      "Could not load the catalog. Please try again.",
      "",
      {
        error: true,
        role: "alert",
        actionLabel: "Retry",
        onAction: loadProducts,
      }
    )
  );
}

function placeholder() {
  const el = document.createElement("div");
  el.className = "card-placeholder";
  el.setAttribute("aria-hidden", "true");
  el.append(iconSpan("box", { size: 40 }));
  const label = document.createElement("span");
  label.className = "card-placeholder-text";
  label.textContent = "No image";
  el.append(label);
  return el;
}

function renderCard(product) {
  const card = document.createElement("article");
  card.className = "card";

  const media = document.createElement("div");
  media.className = "card-media";
  if (/^https?:\/\//i.test(String(product.image_url || "").trim())) {
    const img = document.createElement("img");
    img.src = product.image_url;
    img.alt = product.name || product.product_id;
    img.loading = "lazy";
    img.decoding = "async";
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
  const stock = core.stockInfo(core.productAvailable(product));
  const stockBadgeEl = document.createElement("span");
  stockBadgeEl.className = `badge ${stock.className}`;
  stockBadgeEl.textContent = stock.text;
  meta.append(stockBadgeEl);

  body.append(titleRow, meta);

  if (product.description) {
    const desc = document.createElement("p");
    desc.className = "card-desc";
    desc.textContent = product.description;
    body.append(desc);
  }

  const price = document.createElement("p");
  price.className = "card-price";
  price.textContent = core.formatMoney(product.price);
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

function renderCategories() {
  const categories = core.categoriesOf(state.products);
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

function clearFilters() {
  state.query = "";
  state.category = "all";
  searchEl.value = "";
  updateSearchClear();
  renderCategories();
  render();
}

function render() {
  addButtons.clear();
  if (!state.products.length) {
    setStatus(core.formatCount(0, "product", "products"));
    catalogEl.replaceChildren(
      renderStateCard(
        "box",
        "No products yet",
        "New products will appear here as soon as the shop adds them."
      )
    );
    return;
  }
  const visible = core.filterProducts(state.products, {
    query: state.query,
    category: state.category,
  });
  if (!visible.length) {
    setStatus(core.formatCount(0, "product", "products"));
    catalogEl.replaceChildren(
      renderStateCard(
        "search-normal",
        "No matching products",
        "Try a different keyword or choose another category.",
        {
          actionLabel: "Clear filters",
          actionIcon: "close-circle",
          onAction: clearFilters,
        }
      )
    );
    return;
  }
  catalogEl.replaceChildren(...visible.map(renderCard));
  setStatus(core.formatCount(visible.length, "product", "products"));
  syncAddButtons();
}

function updateSearchClear() {
  if (searchClear) searchClear.hidden = !searchEl.value;
}

function handleSearchInput() {
  state.query = searchEl.value;
  updateSearchClear();
  if (state.catalogLoaded) render();
}

// ---- Order history (Mini App) ----------------------------------------------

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

  const status = core.normalizeStatus(order.status);
  const statusMeta = core.orderStatusMeta(status);
  const statusBadge = document.createElement("span");
  statusBadge.className = `badge ${statusMeta.className}`;
  statusBadge.textContent = statusMeta.label;
  badges.append(statusBadge);

  if (status === "confirmed") {
    const paid =
      String(order.payment_status || "unpaid").toLowerCase() === "paid";
    const payBadge = document.createElement("span");
    payBadge.className = `badge ${paid ? "badge-ok" : "badge-low"}`;
    payBadge.textContent = core.paymentLabel(paid);
    badges.append(payBadge);
  }
  head.append(id, badges);
  card.append(head);

  const dateText = core.formatDate(order.created_at);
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
        item.name ||
          (item.product_id ? `Product ${item.product_id}` : "Item")
      );
      name.textContent = `${itemName} × ${qty}`;
      const price = document.createElement("span");
      price.className = "order-item-price";
      const subtotal =
        item.subtotal != null
          ? Number(item.subtotal)
          : (Number(item.unit_price) || 0) * qty;
      price.textContent = core.formatMoney(subtotal);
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
  totalValue.textContent = core.formatMoney(order.total);
  totalRow.append(totalLabel, totalValue);
  card.append(totalRow);

  return card;
}

function renderOrderSkeletons() {
  const cards = [];
  for (let i = 0; i < 2; i += 1) {
    const card = document.createElement("div");
    card.className = "skeleton-order";
    card.setAttribute("aria-hidden", "true");
    for (const width of ["w-50", "w-30", "w-80", "w-40"]) {
      const line = document.createElement("div");
      line.className = `skeleton-line ${width}`;
      card.append(line);
    }
    cards.push(card);
  }
  return cards;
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
  ordersStatusEl.textContent = core.formatCount(orders.length, "order", "orders");
  ordersList.replaceChildren(...orders.map(renderOrderCard));
}

function renderOrdersLoading() {
  ordersStatusEl.classList.remove("error");
  ordersStatusEl.textContent = "Loading your orders…";
  ordersList.replaceChildren(...renderOrderSkeletons());
}

async function loadOrders({ silent = false } = {}) {
  if (!state.inTelegram) return;
  state.ordersLoading = true;
  if (!silent) renderOrdersLoading();
  ordersRefresh.disabled = true;
  try {
    const res = await shopFetch("/api/shop/orders");
    if (res.status === 401 || res.status === 403) {
      state.ordersLoading = false;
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
    state.ordersLoading = false;
    renderOrdersCount();
    renderOrders();
  } catch (err) {
    console.error("Failed to load orders:", err);
    state.ordersLoading = false;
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
  if (isOrders) {
    loadOrders({ silent: state.ordersLoaded });
  }
}

// ---- Cart ----------------------------------------------------------------

function findProduct(productId) {
  return state.products.find((p) => p.product_id === productId);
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
    const data = [...state.cart.entries()].map(([product_id, qty]) => ({
      product_id,
      qty,
    }));
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(data));
  } catch (err) {
    // Storage unavailable (e.g. private mode): the cart still works for this page.
  }
}

function clampCart() {
  let changed = false;
  for (const [id, qty] of [...state.cart.entries()]) {
    const product = findProduct(id);
    const available = core.productAvailable(product);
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
  const available = Math.min(
    core.productAvailable(product),
    MAX_QTY_PER_ITEM
  );
  const next = Math.min(Math.max(0, Math.trunc(qty)), available);
  if (!product || next <= 0) state.cart.delete(productId);
  else state.cart.set(productId, next);
  saveCart();
  clearCheckoutErrorState();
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
    const available = Math.min(
      core.productAvailable(product),
      MAX_QTY_PER_ITEM
    );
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
  const productName = product.name || product.product_id;
  name.textContent = productName;

  const price = document.createElement("p");
  price.className = "cart-item-price";
  const unit = Number(product.price) || 0;
  price.textContent = `${core.formatMoney(unit)} each · ${core.formatMoney(
    unit * qty
  )}`;

  const controls = document.createElement("div");
  controls.className = "cart-item-controls";
  const available = Math.min(
    core.productAvailable(product),
    MAX_QTY_PER_ITEM
  );
  const minus = qtyButton("−", qty <= 0, () =>
    setCartQty(product.product_id, qty - 1)
  );
  minus.setAttribute("aria-label", `Decrease ${productName}`);
  const count = document.createElement("span");
  count.className = "cart-qty";
  count.textContent = String(qty);
  const plus = qtyButton("+", qty >= available, () =>
    setCartQty(product.product_id, qty + 1)
  );
  plus.setAttribute("aria-label", `Increase ${productName}`);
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
  const status = core.normalizeStatus(order.status);
  orderResultText.textContent =
    `Order #${order.order_id} — total ${core.formatMoney(order.total)}. ` +
    "The shop will contact you to confirm delivery.";
  orderStatusEl.textContent = core.orderStatusText(status);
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
  cartTotal.textContent = core.formatMoney(cartTotalPrice());
  renderCheckoutError();
}

function openCart() {
  lastFocusedBeforeCart = document.activeElement;
  cartPanel.hidden = false;
  cartBackdrop.hidden = false;
  document.body.classList.add("cart-open");
  cartToggle.setAttribute("aria-expanded", "true");
  if (state.inTelegram) prefillCheckout();
  renderCart();
  syncBackButton();
  try {
    cartClose.focus();
  } catch (err) {
    // Focus can fail in unusual webviews; the dialog still works.
  }
}

function closeCart() {
  if (cartPanel.hidden) return;
  cartPanel.hidden = true;
  cartBackdrop.hidden = true;
  document.body.classList.remove("cart-open");
  cartToggle.setAttribute("aria-expanded", "false");
  syncBackButton();
  const target = lastFocusedBeforeCart;
  lastFocusedBeforeCart = null;
  if (
    target &&
    typeof target.focus === "function" &&
    document.contains(target)
  ) {
    try {
      target.focus();
    } catch (err) {
      // Ignore focus restoration failures.
    }
  }
}

function showCheckoutError(message) {
  state.checkoutError = message;
  renderCheckoutError();
}

function clearCheckoutErrorState() {
  state.checkoutError = "";
  checkoutError.textContent = "";
  checkoutError.hidden = true;
}

function renderCheckoutError() {
  if (!state.checkoutError) {
    checkoutError.textContent = "";
    checkoutError.hidden = true;
    return;
  }
  checkoutError.textContent = state.checkoutError;
  checkoutError.hidden = false;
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
  if (event && typeof event.preventDefault === "function") {
    event.preventDefault();
  }
  const entries = cartEntries();
  if (!entries.length) {
    showCheckoutError("Your cart is empty.");
    return;
  }

  const payload = {
    name: nameInput.value.trim(),
    phone: phoneInput.value.trim(),
    address: addressInput.value.trim(),
    items: entries.map(({ product, qty }) => ({
      product_id: product.product_id,
      qty,
    })),
  };
  if (!payload.name) {
    showCheckoutError("Please enter your name.");
    return;
  }
  if (!payload.phone) {
    showCheckoutError("Please enter your phone number.");
    return;
  }
  if (!core.isValidPhone(payload.phone)) {
    showCheckoutError("Please enter a valid phone number.");
    return;
  }
  if (!payload.address) {
    showCheckoutError("Please enter your delivery address.");
    return;
  }

  clearCheckoutErrorState();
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
      const detail = typeof data.detail === "string" ? data.detail : "";
      const retryAfter =
        res.headers && typeof res.headers.get === "function"
          ? res.headers.get("Retry-After")
          : "";
      showCheckoutError(
        core.checkoutErrorMessage({
          status: res.status,
          detail,
          retryAfter,
        })
      );
      return;
    }
    if (!data || !data.order) {
      showCheckoutError(core.checkoutErrorMessage({ status: 500, detail: "" }));
      return;
    }
    state.order = data.order;
    state.cart = new Map();
    saveCart();
    cartItems.replaceChildren();
    if (state.inTelegram) {
      state.ordersCount = (Number(state.ordersCount) || 0) + 1;
      renderOrdersCount();
    }
    clearCheckoutErrorState();
    renderCart();
    syncAddButtons();
    startPolling(state.order.order_id);
    loadProducts();
  } catch (err) {
    console.error("Failed to place order:", err);
    showCheckoutError("Could not place the order. Please try again.");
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
  const firstLoad = !state.catalogLoaded;
  state.catalogError = false;
  if (firstLoad) {
    state.loadingCatalog = true;
    showCatalogLoading();
  } else {
    state.refreshingCatalog = true;
    catalogEl.setAttribute("aria-busy", "true");
  }
  try {
    const res = await fetch("/api/products");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.products = Array.isArray(data.products) ? data.products : [];
    state.catalogLoaded = true;
    state.loadingCatalog = false;
    state.refreshingCatalog = false;
    state.refreshError = false;
    catalogEl.setAttribute("aria-busy", "false");
    clampCart();
    renderCategories();
    render();
    renderCart();
  } catch (err) {
    console.error("Failed to load products:", err);
    state.loadingCatalog = false;
    state.refreshingCatalog = false;
    catalogEl.setAttribute("aria-busy", "false");
    if (firstLoad) {
      state.catalogError = true;
      showCatalogError();
    } else {
      state.refreshError = true;
      setStatus("Could not load the catalog. Please try again.", {
        error: true,
        retry: true,
      });
    }
  }
}

// ---- Global UI events ------------------------------------------------------

function handleGlobalKeydown(event) {
  if (cartPanel.hidden) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeCart();
    return;
  }
  if (event.key !== "Tab") return;
  const focusable = Array.from(
    cartPanel.querySelectorAll(
      'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href]'
    )
  ).filter((el) => !el.hidden && el.getClientRects().length > 0);
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

searchEl.addEventListener("input", handleSearchInput);
searchEl.addEventListener("search", handleSearchInput);
searchEl.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && searchEl.value) {
    event.preventDefault();
    searchEl.value = "";
    handleSearchInput();
  }
});
if (searchClear) {
  searchClear.addEventListener("click", () => {
    searchEl.value = "";
    handleSearchInput();
    searchEl.focus();
  });
}

cartToggle.addEventListener("click", openCart);
cartClose.addEventListener("click", closeCart);
cartBackdrop.addEventListener("click", closeCart);
checkoutForm.addEventListener("submit", placeOrder);
orderViewOrders.addEventListener("click", () => {
  closeCart();
  switchView("orders");
});
orderNewButton.addEventListener("click", resetOrder);
document.addEventListener("keydown", handleGlobalKeydown);

if (window.ShopIcons) window.ShopIcons.hydrate(document);
loadCart();
updateSearchClear();
renderCart();
initTelegramUI();
loadProducts();
