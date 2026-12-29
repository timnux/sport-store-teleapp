// Pure Shop UI helpers: catalog filtering, validation, formatting and English
// error/status text. Loaded in the browser as window.ShopCore and required
// directly by the Node tests (UMD). The Shop Mini App UI is English-only.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ShopCore = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STATUS_CLASS = {
    pending: "badge-pending",
    confirmed: "badge-ok",
    rejected: "badge-out",
  };

  const STATUS_LABELS = {
    pending: "Waiting for confirmation",
    confirmed: "Confirmed",
    rejected: "Rejected",
  };

  const STATUS_TEXT = {
    pending: "Waiting for shop confirmation",
    confirmed: "Confirmed — your order is being prepared",
    rejected: "Rejected — the shop could not accept this order",
  };

  const SESSION_EXPIRED =
    "Your Telegram session expired. Close and reopen the Shop from Telegram, then try again.";
  const GENERIC_CHECKOUT_ERROR =
    "Could not place the order. Please try again.";

  const ENGLISH_DETAIL_MESSAGES = {
    "please enter your name.": "Please enter your name.",
    "please enter your phone number.": "Please enter your phone number.",
    "please enter a valid phone number.":
      "Please enter a valid phone number.",
    "please enter your delivery address.":
      "Please enter your delivery address.",
    "could not create the order.": GENERIC_CHECKOUT_ERROR,
    "could not place the order.": GENERIC_CHECKOUT_ERROR,
    "could not place the order. please try again.": GENERIC_CHECKOUT_ERROR,
    "missing telegram user.": SESSION_EXPIRED,
  };

  function formatCount(count, singular, plural) {
    const n = Math.max(0, Math.trunc(Number(count) || 0));
    return `${n} ${n === 1 ? singular : plural}`;
  }

  function formatMoney(amount) {
    const value = Number(amount);
    const safe = Number.isFinite(value) ? value : 0;
    const sign = safe < 0 ? "-" : "";
    const formatter = new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return sign + "$" + formatter.format(Math.abs(safe));
  }

  function formatDate(value) {
    const text = String(value == null ? "" : value).trim();
    if (!text) return "";
    const date = new Date(text);
    if (Number.isNaN(date.getTime())) return text;
    try {
      return date.toLocaleDateString("en-US", {
        year: "numeric",
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      });
    } catch (err) {
      return text;
    }
  }

  function productAvailable(product) {
    const value = Number(product && product.available);
    return Number.isFinite(value) ? Math.max(0, Math.trunc(value)) : 0;
  }

  function filterProducts(products, options) {
    const list = Array.isArray(products) ? products : [];
    const opts = options || {};
    const category =
      String(opts.category == null ? "all" : opts.category)
        .trim()
        .toLowerCase() || "all";
    const query = String(opts.query == null ? "" : opts.query)
      .trim()
      .toLowerCase();
    return list.filter(function (product) {
      if (!product) return false;
      if (
        category !== "all" &&
        String(product.category == null ? "" : product.category)
          .trim()
          .toLowerCase() !== category
      ) {
        return false;
      }
      if (!query) return true;
      const haystack = [
        product.product_id,
        product.name,
        product.category,
        product.description,
      ]
        .map(function (value) {
          return value == null ? "" : String(value);
        })
        .join(" ")
        .toLowerCase();
      return haystack.indexOf(query) !== -1;
    });
  }

  function categoriesOf(products) {
    const list = Array.isArray(products) ? products : [];
    const seen = {};
    for (const product of list) {
      const value = String(
        product && product.category != null ? product.category : ""
      )
        .trim()
        .toLowerCase();
      if (value) seen[value] = true;
    }
    return Object.keys(seen).sort();
  }

  function stockInfo(available) {
    const count = Math.max(0, Math.trunc(Number(available) || 0));
    if (count <= 0) {
      return { state: "out", className: "badge-out", text: "Out of stock" };
    }
    if (count <= 2) {
      return {
        state: "low",
        className: "badge-low",
        text: `Only ${count} left`,
      };
    }
    return {
      state: "in",
      className: "badge-stock",
      text: `In stock: ${count}`,
    };
  }

  function normalizeStatus(status) {
    return String(status == null ? "" : status).trim().toLowerCase() || "pending";
  }

  function orderStatusMeta(status) {
    const key = normalizeStatus(status);
    const known = Object.prototype.hasOwnProperty.call(STATUS_LABELS, key);
    return {
      status: key,
      label: known ? STATUS_LABELS[key] : key,
      className: STATUS_CLASS[key] || "badge-pending",
    };
  }

  function orderStatusText(status) {
    const key = normalizeStatus(status);
    return Object.prototype.hasOwnProperty.call(STATUS_TEXT, key)
      ? STATUS_TEXT[key]
      : key;
  }

  function paymentLabel(paid) {
    return paid ? "Paid" : "Unpaid";
  }

  // Mirrors app/web_orders.py phone validation: accepts Khmer digits
  // (U+17E0..U+17E9), common separators, optional leading "+", 6-15 digits.
  function isValidPhone(value) {
    let text = String(value == null ? "" : value).trim();
    text = text.replace(/[\u17E0-\u17E9]/g, function (ch) {
      return String(ch.charCodeAt(0) - 0x17e0);
    });
    const separators = [" ", "-", ".", "(", ")"];
    for (const sep of separators) text = text.split(sep).join("");
    const hasPlus = text.charAt(0) === "+";
    const digits = hasPlus ? text.slice(1) : text;
    return /^\d+$/.test(digits) && digits.length >= 6 && digits.length <= 15;
  }

  function hasKhmerScript(text) {
    return /[\u1780-\u17FF]/.test(String(text == null ? "" : text));
  }

  // The UI is English-only, so server details in Khmer (e.g. a Telegram user
  // with language_code "km" hitting the rate limit) never leak into the page.
  function checkoutErrorMessage(options) {
    const opts = options || {};
    const status = Number(opts.status) || 0;
    const detail = String(opts.detail == null ? "" : opts.detail).trim();
    const retryAfter = Math.max(0, Math.ceil(Number(opts.retryAfter) || 0));

    if (status === 401 || status === 403 || /session expired/i.test(detail)) {
      return SESSION_EXPIRED;
    }
    if (status === 429) {
      return retryAfter > 0
        ? `Too many order attempts. Please wait ${retryAfter} seconds and try again.`
        : "Too many order attempts. Please wait a moment and try again.";
    }
    if (status === 422) {
      return "Please check your order details and try again.";
    }

    const lower = detail.toLowerCase();
    if (Object.prototype.hasOwnProperty.call(ENGLISH_DETAIL_MESSAGES, lower)) {
      return ENGLISH_DETAIL_MESSAGES[lower];
    }
    let match = detail.match(/^Not enough stock for (.+)$/i);
    if (match) return `Not enough stock for ${match[1].trim()}.`;
    match = detail.match(/^Product ['"](.+?)['"] not found$/i);
    if (match) return `Product ${match[1]} was not found.`;
    if (detail && !hasKhmerScript(detail)) return detail;
    return GENERIC_CHECKOUT_ERROR;
  }

  return {
    STATUS_CLASS: STATUS_CLASS,
    formatCount: formatCount,
    formatMoney: formatMoney,
    formatDate: formatDate,
    productAvailable: productAvailable,
    filterProducts: filterProducts,
    categoriesOf: categoriesOf,
    stockInfo: stockInfo,
    normalizeStatus: normalizeStatus,
    orderStatusMeta: orderStatusMeta,
    orderStatusText: orderStatusText,
    paymentLabel: paymentLabel,
    isValidPhone: isValidPhone,
    hasKhmerScript: hasKhmerScript,
    checkoutErrorMessage: checkoutErrorMessage,
  };
});
