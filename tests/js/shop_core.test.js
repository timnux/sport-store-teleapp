// Offline tests for the English-only Shop Mini App pure helpers and static UI
// assets. Dependency-free: run with `node tests/js/shop_core.test.js`.
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const core = require("../../web/shop_core.js");

const WEB_DIR = path.join(__dirname, "..", "..", "web");
const readWeb = (name) => fs.readFileSync(path.join(WEB_DIR, name), "utf8");

const KHMER_DETAIL =
  "\u17A2\u17D2\u1793\u1780\u1794\u17B6\u1793\u1792\u17D2\u179C\u17BE\u179F" +
  "\u17C6\u1793\u17BE\u179C\u17C1\u1784\u1796\u17C1\u1780\u17D4";

const PRODUCTS = [
  {
    product_id: "001",
    name: "Nike Air Zoom size 42",
    category: "Shoes",
    description: "Running shoes",
    price: 120,
    available: 2,
  },
  {
    product_id: "002",
    name: "Adidas Ultraboost",
    category: "shoes",
    description: "",
    price: 140,
    available: 0,
  },
  {
    product_id: "010",
    name: "Sandal",
    category: "Accessories",
    description: "Comfortable",
    price: 20,
    available: 10,
  },
];

function testExports() {
  const expected = [
    "STATUS_CLASS",
    "formatCount",
    "formatMoney",
    "formatDate",
    "productAvailable",
    "filterProducts",
    "categoriesOf",
    "stockInfo",
    "normalizeStatus",
    "orderStatusMeta",
    "orderStatusText",
    "paymentLabel",
    "isValidPhone",
    "hasKhmerScript",
    "checkoutErrorMessage",
  ];
  for (const name of expected) {
    assert.ok(
      Object.prototype.hasOwnProperty.call(core, name),
      `missing export: ${name}`
    );
  }
  assert.strictEqual(typeof core.filterProducts, "function");
  assert.deepStrictEqual(core.STATUS_CLASS, {
    pending: "badge-pending",
    confirmed: "badge-ok",
    rejected: "badge-out",
  });
  console.log("ok: shop core exports all helpers");
}

function testFormatting() {
  assert.strictEqual(core.formatCount(0, "product", "products"), "0 products");
  assert.strictEqual(core.formatCount(1, "product", "products"), "1 product");
  assert.strictEqual(core.formatCount("2", "product", "products"), "2 products");
  assert.strictEqual(core.formatCount(-3, "order", "orders"), "0 orders");
  assert.strictEqual(core.formatCount(1, "order", "orders"), "1 order");

  assert.strictEqual(core.formatMoney(120), "$120.00");
  assert.strictEqual(core.formatMoney(20), "$20.00");
  assert.strictEqual(core.formatMoney(0), "$0.00");
  assert.strictEqual(core.formatMoney("1234.5"), "$1,234.50");
  assert.strictEqual(core.formatMoney(-5), "-$5.00");
  assert.strictEqual(core.formatMoney("not-a-number"), "$0.00");

  assert.strictEqual(
    core.formatDate("2020-01-02T04:00:00Z"),
    "Jan 2, 2020"
  );
  assert.strictEqual(core.formatDate("2024-12-31T23:59:59Z"), "Dec 31, 2024");
  assert.strictEqual(core.formatDate(""), "");
  assert.strictEqual(core.formatDate(null), "");
  assert.strictEqual(core.formatDate("not-a-date"), "not-a-date");
  console.log("ok: count, money and date formatting");
}

function testAvailabilityAndCatalog() {
  assert.strictEqual(core.productAvailable({ available: 3 }), 3);
  assert.strictEqual(core.productAvailable({ available: "2" }), 2);
  assert.strictEqual(core.productAvailable({ available: 2.9 }), 2);
  assert.strictEqual(core.productAvailable({ available: -4 }), 0);
  assert.strictEqual(core.productAvailable({}), 0);
  assert.strictEqual(core.productAvailable(null), 0);

  const ids = (list) => list.map((p) => p.product_id);
  assert.deepStrictEqual(ids(core.filterProducts(PRODUCTS, {})), [
    "001",
    "002",
    "010",
  ]);
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { query: "nike" })),
    ["001"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { query: "  ZOOM " })),
    ["001"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { query: "shoes" })),
    ["001", "002"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { query: "010" })),
    ["010"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { query: "comfortable" })),
    ["010"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { category: "SHOES" })),
    ["001", "002"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { category: "shoes", query: "adidas" })),
    ["002"]
  );
  assert.deepStrictEqual(
    ids(core.filterProducts(PRODUCTS, { category: "all", query: "" })),
    ["001", "002", "010"]
  );
  assert.deepStrictEqual(
    core.filterProducts(PRODUCTS, { query: "zzz" }),
    []
  );
  assert.deepStrictEqual(
    core.filterProducts(PRODUCTS, { category: "accessories", query: "nike" }),
    []
  );
  assert.deepStrictEqual(core.filterProducts(null, {}), []);
  assert.deepStrictEqual(
    ids(core.filterProducts([null, PRODUCTS[0], undefined], {})),
    ["001"]
  );

  assert.deepStrictEqual(core.categoriesOf(PRODUCTS), [
    "accessories",
    "shoes",
  ]);
  assert.deepStrictEqual(core.categoriesOf([]), []);
  assert.deepStrictEqual(core.categoriesOf(null), []);
  assert.deepStrictEqual(
    core.categoriesOf([{ category: "  " }, { category: "Shoes" }, null, { category: "shoes" }]),
    ["shoes"]
  );
  console.log("ok: catalog filtering and categories");
}

function testStockAndStatus() {
  assert.deepStrictEqual(core.stockInfo(0), {
    state: "out",
    className: "badge-out",
    text: "Out of stock",
  });
  assert.strictEqual(core.stockInfo(-2).state, "out");
  assert.deepStrictEqual(core.stockInfo(1), {
    state: "low",
    className: "badge-low",
    text: "Only 1 left",
  });
  assert.deepStrictEqual(core.stockInfo("2"), {
    state: "low",
    className: "badge-low",
    text: "Only 2 left",
  });
  assert.deepStrictEqual(core.stockInfo(3), {
    state: "in",
    className: "badge-stock",
    text: "In stock: 3",
  });

  assert.strictEqual(core.normalizeStatus(undefined), "pending");
  assert.strictEqual(core.normalizeStatus(" CONFIRMED "), "confirmed");
  assert.deepStrictEqual(core.orderStatusMeta("confirmed"), {
    status: "confirmed",
    label: "Confirmed",
    className: "badge-ok",
  });
  assert.deepStrictEqual(core.orderStatusMeta("rejected"), {
    status: "rejected",
    label: "Rejected",
    className: "badge-out",
  });
  assert.deepStrictEqual(core.orderStatusMeta("pending"), {
    status: "pending",
    label: "Waiting for confirmation",
    className: "badge-pending",
  });
  assert.deepStrictEqual(core.orderStatusMeta("shipped"), {
    status: "shipped",
    label: "shipped",
    className: "badge-pending",
  });

  assert.strictEqual(
    core.orderStatusText("pending"),
    "Waiting for shop confirmation"
  );
  assert.strictEqual(
    core.orderStatusText("confirmed"),
    "Confirmed — your order is being prepared"
  );
  assert.strictEqual(
    core.orderStatusText("rejected"),
    "Rejected — the shop could not accept this order"
  );
  assert.strictEqual(core.orderStatusText("unknown"), "unknown");

  assert.strictEqual(core.paymentLabel(true), "Paid");
  assert.strictEqual(core.paymentLabel(false), "Unpaid");
  console.log("ok: stock, order status and payment labels");
}

function testPhoneAndScriptDetection() {
  const valid = [
    "012 345 678",
    "012345678",
    "+855 12 345 678",
    "012-345-678",
    "(012) 345.678",
    "123456",
    "123456789012345",
    "\u17E0\u17E1\u17E2 \u17E3\u17E4\u17E5",
  ];
  for (const phone of valid) {
    assert.strictEqual(core.isValidPhone(phone), true, `expected valid: ${phone}`);
  }
  const invalid = [
    "",
    "   ",
    "abc",
    "12345",
    "1234567890123456",
    "++123456",
    "012 345 678x",
    "012#345678",
    "0123456789012345678",
    null,
  ];
  for (const phone of invalid) {
    assert.strictEqual(core.isValidPhone(phone), false, `expected invalid: ${phone}`);
  }

  assert.strictEqual(core.hasKhmerScript("Sandal"), false);
  assert.strictEqual(core.hasKhmerScript(""), false);
  assert.strictEqual(core.hasKhmerScript(KHMER_DETAIL), true);
  assert.strictEqual(core.hasKhmerScript("\u17E0"), true);
  console.log("ok: phone validation and Khmer script detection");
}

function testCheckoutErrorMessages() {
  const sessionExpired = core.checkoutErrorMessage({
    status: 401,
    detail: "Missing Telegram init data",
  });
  assert.ok(sessionExpired.includes("Telegram session expired"), sessionExpired);

  assert.ok(
    core
      .checkoutErrorMessage({ status: 403, detail: "Forbidden" })
      .includes("Telegram session expired")
  );
  assert.ok(
    core
      .checkoutErrorMessage({ status: 400, detail: "Session expired" })
      .includes("Telegram session expired")
  );
  assert.strictEqual(
    core.checkoutErrorMessage({ status: 429, detail: KHMER_DETAIL, retryAfter: "45" }),
    "Too many order attempts. Please wait 45 seconds and try again."
  );
  assert.strictEqual(
    core.checkoutErrorMessage({ status: 429, detail: KHMER_DETAIL }),
    "Too many order attempts. Please wait a moment and try again."
  );
  assert.strictEqual(
    core.checkoutErrorMessage({ status: 422, detail: "Unprocessable Entity" }),
    "Please check your order details and try again."
  );

  const known = {
    "Please enter your name.": "Please enter your name.",
    "Please enter your phone number.": "Please enter your phone number.",
    "Please enter a valid phone number.": "Please enter a valid phone number.",
    "Please enter your delivery address.": "Please enter your delivery address.",
    "Could not create the order.": "Could not place the order. Please try again.",
    "Missing Telegram user.": sessionExpired,
  };
  for (const [detail, expected] of Object.entries(known)) {
    assert.strictEqual(
      core.checkoutErrorMessage({ status: 400, detail }),
      expected,
      detail
    );
  }

  assert.strictEqual(
    core.checkoutErrorMessage({
      status: 409,
      detail: "Not enough stock for Sandal",
    }),
    "Not enough stock for Sandal."
  );
  assert.strictEqual(
    core.checkoutErrorMessage({
      status: 409,
      detail: "Product '999' not found",
    }),
    "Product 999 was not found."
  );
  assert.strictEqual(
    core.checkoutErrorMessage({
      status: 409,
      detail: 'Product "A1" not found',
    }),
    "Product A1 was not found."
  );
  assert.strictEqual(
    core.checkoutErrorMessage({ status: 400, detail: "Some other problem" }),
    "Some other problem"
  );

  const generic = "Could not place the order. Please try again.";
  assert.strictEqual(
    core.checkoutErrorMessage({ status: 500, detail: "" }),
    generic
  );
  const filtered = core.checkoutErrorMessage({
    status: 400,
    detail: KHMER_DETAIL,
  });
  assert.strictEqual(filtered, generic);
  assert.strictEqual(core.hasKhmerScript(filtered), false);
  console.log("ok: checkout errors are mapped to English-only messages");
}

function testStaticAssets() {
  const indexHtml = readWeb("index.html");
  const appJs = readWeb("app.js");
  const coreJs = readWeb("shop_core.js");
  const stylesCss = readWeb("styles.css");
  const assets = { "index.html": indexHtml, "app.js": appJs, "shop_core.js": coreJs, "styles.css": stylesCss };

  for (const [name, content] of Object.entries(assets)) {
    assert.strictEqual(
      core.hasKhmerScript(content),
      false,
      `${name} must not contain Khmer UI text`
    );
  }

  // English-only static markup: no language toggle or i18n hooks.
  const noI18n = ["lang-switch", "lang-button", "data-i18n", "shop_lang"];
  for (const token of noI18n) {
    assert.strictEqual(indexHtml.includes(token), false, `index.html has ${token}`);
    assert.strictEqual(appJs.includes(token), false, `app.js has ${token}`);
  }
  assert.ok(indexHtml.includes('<html lang="en">'));
  assert.ok(indexHtml.includes("Sport Store"));

  // Script order: icons.js -> shop_core.js -> app.js.
  const iconsAt = indexHtml.indexOf('src="icons.js"');
  const coreAt = indexHtml.indexOf('src="shop_core.js"');
  const appAt = indexHtml.indexOf('src="app.js"');
  assert.ok(iconsAt > 0 && coreAt > iconsAt && appAt > coreAt, "script order");

  // Every element looked up by app.js exists in index.html.
  const htmlIds = new Set(
    Array.from(indexHtml.matchAll(/\bid="([^"]+)"/g), (m) => m[1])
  );
  const lookups = Array.from(
    appJs.matchAll(/getElementById\(\s*["']([^"']+)["']\s*\)/g),
    (m) => m[1]
  );
  assert.ok(lookups.length > 20, "expected many getElementById lookups");
  for (const id of lookups) {
    assert.ok(htmlIds.has(id), `app.js references missing id: ${id}`);
  }

  // Key accessibility and UX hooks.
  assert.ok(indexHtml.includes('id="search-clear"'));
  assert.ok(indexHtml.includes('role="dialog"'));
  assert.ok(indexHtml.includes('aria-modal="true"'));
  assert.ok(indexHtml.includes('aria-labelledby="cart-title"'));
  assert.ok(indexHtml.includes('aria-haspopup="dialog"'));
  assert.ok(/id="order-result"[^>]*role="status"[^>]*aria-live="polite"/.test(indexHtml));

  for (const token of [
    "skeleton-card",
    "skeleton-order",
    "catalog-state",
    "clearFilters",
    "isValidPhone",
    "filterProducts",
    "cart-open",
    "Escape",
    "Tab",
    "Try again",
  ]) {
    assert.ok(appJs.includes(token), `app.js missing UX hook: ${token}`);
  }
  for (const token of [
    ".search-clear",
    ".card-placeholder-text",
    ".skeleton-card",
    ".skeleton-order",
    ".skeleton-media",
    ".skeleton-line",
    "@keyframes skeleton-shimmer",
    "body.cart-open",
    "@media (prefers-reduced-motion: reduce)",
  ]) {
    assert.ok(stylesCss.includes(token), `styles.css missing rule: ${token}`);
  }
  console.log("ok: static assets are English-only with required UX hooks");
}

function main() {
  testExports();
  testFormatting();
  testAvailabilityAndCatalog();
  testStockAndStatus();
  testPhoneAndScriptDetection();
  testCheckoutErrorMessages();
  testStaticAssets();
  console.log("\nAll shop core tests passed");
}

try {
  main();
} catch (err) {
  console.error(err);
  process.exit(1);
}
