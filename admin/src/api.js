const API_BASE = "/api/admin";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getInitData() {
  try {
    return window.Telegram?.WebApp?.initData || "";
  } catch {
    return "";
  }
}

export function initTelegram() {
  const tg = window.Telegram?.WebApp;
  if (!tg) {
    document.documentElement.dataset.theme = "light";
    return null;
  }
  document.documentElement.dataset.theme = tg.colorScheme === "dark" ? "dark" : "light";
  try {
    tg.ready();
    tg.expand();
  } catch {
    // Older Telegram clients may not implement every method.
  }
  return tg;
}

function errorMessage(data, fallback) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) {
    const loc = Array.isArray(detail[0].loc) ? detail[0].loc[detail[0].loc.length - 1] : "";
    return loc ? `${loc}: ${detail[0].msg}` : detail[0].msg;
  }
  return fallback;
}

async function request(path, { method = "GET", body, query, rawBody, contentType } = {}) {
  const initData = getInitData();
  if (!initData) {
    throw new ApiError("Open this dashboard from Telegram.", 401);
  }
  let url = `${API_BASE}${path}`;
  if (query) {
    const params = new URLSearchParams();
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        params.set(key, value);
      }
    });
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }
  const headers = { "X-Telegram-Init-Data": initData };
  let payload;
  if (rawBody !== undefined) {
    headers["Content-Type"] = contentType || "application/octet-stream";
    payload = rawBody;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, { method, headers, body: payload });
  } catch {
    throw new ApiError("Network error. Please try again.", 0);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new ApiError(errorMessage(data, "Request failed."), response.status);
  }
  return data;
}

export const api = {
  me: () => request("/me"),
  dashboard: () => request("/dashboard"),
  orders: (params) => request("/orders", { query: params }),
  confirmOrder: (orderId) =>
    request(`/orders/${encodeURIComponent(orderId)}/confirm`, { method: "POST" }),
  rejectOrder: (orderId) =>
    request(`/orders/${encodeURIComponent(orderId)}/reject`, { method: "POST" }),
  markPaid: (orderId) =>
    request(`/orders/${encodeURIComponent(orderId)}/mark_paid`, { method: "POST" }),
  products: () => request("/products"),
  updateProduct: (productId, changes) =>
    request(`/products/${encodeURIComponent(productId)}`, {
      method: "PATCH",
      body: changes,
    }),
  uploadProductImage: (productId, file) =>
    request(`/products/${encodeURIComponent(productId)}/image`, {
      method: "POST",
      rawBody: file,
      contentType: file.type || "application/octet-stream",
    }),
  customers: (q) => request("/customers", { query: { q } }),
  alerts: (status) => request("/alerts", { query: { status } }),
  resolveAlert: (alertId) =>
    request(`/alerts/${encodeURIComponent(alertId)}/resolve`, { method: "POST" }),
};
