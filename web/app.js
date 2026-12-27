const CATEGORY_EMOJI = {
  shoes: "👟",
  sandals: "🩴",
  shirt: "👕",
  pants: "👖",
  cap: "🧢",
  bag: "🎒",
};

const ORDER_STATUS_TEXT = {
  pending: "Waiting for shop confirmation",
  confirmed: "Confirmed — your order is being prepared",
  rejected: "Rejected — the shop could not accept this order",
};

const CART_STORAGE_KEY = "shop_cart";
const MAX_QTY_PER_ITEM = 99;
const ORDER_POLL_MS = 5000;

const state = {
  products: [],
  query: "",
  category: "all",
  cart: new Map(),
  order: null,
};

const catalogEl = document.getElementById("catalog");
const statusEl = document.getElementById("status");
const searchEl = document.getElementById("search");
const categoriesEl = document.getElementById("categories");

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
const checkoutError = document.getElementById("checkout-error");
const nameInput = document.getElementById("customer-name");
const phoneInput = document.getElementById("customer-phone");
const addressInput = document.getElementById("customer-address");
const placeOrderButton = document.getElementById("place-order");
const orderResult = document.getElementById("order-result");
const orderResultText = document.getElementById("order-result-text");
const orderStatusEl = document.getElementById("order-status");
const orderNewButton = document.getElementById("order-new");

const addButtons = new Map();
let pollTimer = null;

const currency = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

function isImageUrl(url) {
  return /^https?:\/\//i.test(String(url || "").trim());
}

function categoryEmoji(category) {
  return CATEGORY_EMOJI[String(category || "").toLowerCase()] || "📦";
}

function setStatus(text, { error = false } = {}) {
  statusEl.replaceChildren();
  statusEl.classList.toggle("error", error);
  statusEl.textContent = text;
  if (error) {
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = "Retry";
    retry.addEventListener("click", loadProducts);
    statusEl.append(retry);
  }
}

function placeholder(product) {
  const el = document.createElement("div");
  el.className = "card-placeholder";
  el.setAttribute("aria-hidden", "true");
  el.textContent = categoryEmoji(product.category);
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
    img.addEventListener("error", () => media.replaceChildren(placeholder(product)));
    media.append(img);
  } else {
    media.append(placeholder(product));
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
}

function closeCart() {
  cartPanel.hidden = true;
  cartBackdrop.hidden = true;
  cartToggle.setAttribute("aria-expanded", "false");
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
    const res = await fetch("/api/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = typeof data.detail === "string" ? data.detail : "";
      throw new Error(detail || "Could not place the order. Please try again.");
    }
    state.order = data.order;
    state.cart = new Map();
    saveCart();
    cartItems.replaceChildren();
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
orderNewButton.addEventListener("click", resetOrder);

loadCart();
renderCart();
loadProducts();
