// Offline browser-style tests for the English-only Shop UI (web/app.js).
// Uses a tiny fake DOM parsed from web/index.html and mocked fetch/timers.
// Dependency-free: run with `node tests/js/shop_app.test.js`.
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB_DIR = path.join(__dirname, "..", "..", "web");
const HTML_SOURCE = fs.readFileSync(path.join(WEB_DIR, "index.html"), "utf8");
const SHOP_CORE_SOURCE = fs.readFileSync(
  path.join(WEB_DIR, "shop_core.js"),
  "utf8"
);
const APP_SOURCE = fs.readFileSync(path.join(WEB_DIR, "app.js"), "utf8");

const KHMER_DETAIL =
  "\u17A2\u17D2\u1793\u1780\u1794\u17B6\u1793\u1792\u17D2\u179C\u17BE\u179F" +
  "\u17C6\u1793\u17BE\u179C\u17C1\u1784\u1796\u17C1\u1780\u17D4";

const PRODUCTS = [
  {
    product_id: "001",
    name: "Nike Air Zoom size 42",
    category: "shoes",
    price: 120,
    available: 2,
    image_url: "",
    description: "Running shoes",
  },
  {
    product_id: "002",
    name: "Adidas Ultraboost",
    category: "shoes",
    price: 140,
    available: 1,
    image_url: "https://example.com/adidas.jpg",
    description: "",
  },
  {
    product_id: "010",
    name: "Sandal",
    category: "accessories",
    price: 20,
    available: 0,
    image_url: "",
    description: "Comfortable",
  },
];

const SESSION_BODY = {
  user: {
    id: 555001,
    first_name: "Sokha",
    last_name: "Chan",
    username: "sokha",
    language_code: "km",
  },
  profile: {
    name: "Sokha Chan",
    phone: "012345678",
    address: "Phnom Penh",
  },
  orders_count: 2,
};

const ORDER_HISTORY = [
  {
    order_id: "003",
    customer_id: "001",
    customer: { name: "Sokha Chan", phone: "012345678", address: "Phnom Penh" },
    items: [
      {
        product_id: "010",
        name: "Sandal",
        qty: 2,
        unit_price: 20,
        subtotal: 40,
      },
    ],
    total: 40,
    status: "confirmed",
    payment_status: "paid",
    created_at: "2020-01-02T04:00:00Z",
    channel: "telegram",
  },
  {
    order_id: "001",
    customer_id: "001",
    customer: { name: "Sokha Chan", phone: "012345678", address: "Phnom Penh" },
    items: [
      {
        product_id: "001",
        name: "Nike Air Zoom size 42",
        qty: 1,
        unit_price: 120,
        subtotal: 120,
      },
    ],
    total: 120,
    status: "rejected",
    payment_status: "",
    created_at: "2020-01-01T00:00:00Z",
    channel: "telegram",
  },
  {
    order_id: "005",
    customer_id: "001",
    customer: { name: "Sokha Chan", phone: "012345678", address: "Phnom Penh" },
    items: [],
    total: 20,
    status: "pending",
    payment_status: "unpaid",
    created_at: "bad-date",
    channel: "telegram",
  },
];

// ---- Minimal fake DOM ------------------------------------------------------

const VOID_TAGS = new Set([
  "area",
  "base",
  "br",
  "col",
  "embed",
  "hr",
  "img",
  "input",
  "link",
  "meta",
  "param",
  "source",
  "track",
  "wbr",
]);

class TextNode {
  constructor(text) {
    this.nodeType = 3;
    this.parentNode = null;
    this._text = String(text);
  }

  get textContent() {
    return this._text;
  }

  set textContent(value) {
    this._text = String(value);
  }
}

function decodeEntities(text) {
  return text
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

class Element {
  constructor(tag, document) {
    this.nodeType = 1;
    this.tagName = String(tag).toUpperCase();
    this.ownerDocument = document;
    this.attributes = new Map();
    this.children = [];
    this.parentNode = null;
    this._listeners = new Map();
    this.dataset = {};
    this.style = {};
    this.value = "";
    this._innerHTML = "";
  }

  get childNodes() {
    return this.children;
  }

  get className() {
    return this.attributes.get("class") || "";
  }

  set className(value) {
    this.attributes.set("class", String(value));
  }

  get classList() {
    const el = this;
    const list = () =>
      String(el.className || "")
        .split(/\s+/)
        .filter(Boolean);
    const save = (items) => {
      el.className = Array.from(new Set(items)).join(" ");
    };
    return {
      add(...names) {
        const items = list();
        for (const name of names) {
          if (name && !items.includes(name)) items.push(name);
        }
        save(items);
      },
      remove(...names) {
        save(list().filter((name) => !names.includes(name)));
      },
      toggle(name, force) {
        const items = list();
        const has = items.includes(name);
        const want = force === undefined ? !has : Boolean(force);
        if (want && !has) items.push(name);
        if (!want && has) items.splice(items.indexOf(name), 1);
        save(items);
        return want;
      },
      contains(name) {
        return list().includes(name);
      },
    };
  }

  get hidden() {
    return this.attributes.has("hidden");
  }

  set hidden(value) {
    if (value) this.attributes.set("hidden", "");
    else this.attributes.delete("hidden");
  }

  get disabled() {
    return this.attributes.has("disabled");
  }

  set disabled(value) {
    if (value) this.attributes.set("disabled", "");
    else this.attributes.delete("disabled");
  }

  get textContent() {
    return this.children.map((child) => child.textContent).join("");
  }

  set textContent(value) {
    this.children = [];
    if (value !== "" && value != null) {
      const node = new TextNode(value);
      node.parentNode = this;
      this.children.push(node);
    }
  }

  get innerHTML() {
    return this._innerHTML;
  }

  set innerHTML(value) {
    this._innerHTML = String(value);
    this.children = [];
  }

  setAttribute(name, value) {
    this.attributes.set(String(name), String(value));
  }

  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }

  hasAttribute(name) {
    return this.attributes.has(name);
  }

  removeAttribute(name) {
    this.attributes.delete(name);
  }

  append(...nodes) {
    for (const node of nodes) {
      if (node == null) continue;
      const child = typeof node === "object" ? node : new TextNode(node);
      if (child.parentNode) {
        const siblings = child.parentNode.children;
        const index = siblings.indexOf(child);
        if (index !== -1) siblings.splice(index, 1);
      }
      child.parentNode = this;
      this.children.push(child);
    }
  }

  replaceChildren(...nodes) {
    for (const child of this.children) child.parentNode = null;
    this.children = [];
    this.append(...nodes);
  }

  contains(node) {
    let current = node;
    while (current) {
      if (current === this) return true;
      current = current.parentNode;
    }
    return false;
  }

  addEventListener(type, fn) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }

  dispatchEvent(event) {
    if (!event.target) event.target = this;
    event.currentTarget = this;
    const list = this._listeners.get(event.type) || [];
    for (const fn of [...list]) fn(event);
    return !event.defaultPrevented;
  }

  click() {
    if (this.disabled) return;
    this.dispatchEvent(makeEvent("click"));
  }

  focus() {
    if (this.ownerDocument && this.ownerDocument.contains(this)) {
      this.ownerDocument.activeElement = this;
    }
  }

  getClientRects() {
    let node = this;
    while (node && node.nodeType === 1) {
      if (node.hidden) return [];
      node = node.parentNode;
    }
    if (!this.ownerDocument || !this.ownerDocument.contains(this)) return [];
    return [{ width: 1, height: 1 }];
  }

  querySelectorAll(selector) {
    const selectors = selector.split(",").map((part) => part.trim());
    const matches = (el) => selectors.some((part) => matchesSelector(el, part));
    const out = [];
    const walk = (node) => {
      for (const child of node.children) {
        if (child.nodeType !== 1) continue;
        if (matches(child)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }
}

function matchesSelector(el, selector) {
  const match = selector.match(
    /^([a-zA-Z]+)(?::not\(\[([a-zA-Z-]+)\]\))?(?:\[([a-zA-Z-]+)\])?$/
  );
  if (!match) return false;
  const tag = match[1].toLowerCase();
  const notAttr = match[2];
  const hasAttr = match[3];
  if (el.tagName.toLowerCase() !== tag) return false;
  if (notAttr && el.hasAttribute(notAttr)) return false;
  if (hasAttr && !el.hasAttribute(hasAttr)) return false;
  return true;
}

function makeEvent(type, props = {}) {
  const event = Object.assign(
    { type, defaultPrevented: false, target: null, currentTarget: null },
    props
  );
  event.preventDefault = () => {
    event.defaultPrevented = true;
  };
  event.stopPropagation = () => {};
  return event;
}

class Document {
  constructor() {
    this.documentElement = null;
    this.body = null;
    this.activeElement = null;
    this._listeners = new Map();
  }

  createElement(tag) {
    return new Element(tag, this);
  }

  createTextNode(text) {
    return new TextNode(text);
  }

  getElementById(id) {
    const find = (node) => {
      if (!node || node.nodeType !== 1) return null;
      if (node.attributes.get("id") === id) return node;
      for (const child of node.children) {
        const found = find(child);
        if (found) return found;
      }
      return null;
    };
    return find(this.documentElement);
  }

  contains(node) {
    let current = node;
    while (current) {
      if (current === this.documentElement) return true;
      current = current.parentNode;
    }
    return false;
  }

  addEventListener(type, fn) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }

  dispatchEvent(event) {
    if (!event.target) event.target = this;
    event.currentTarget = this;
    const list = this._listeners.get(event.type) || [];
    for (const fn of [...list]) fn(event);
    return !event.defaultPrevented;
  }
}

function parseAttributes(text) {
  const attrs = [];
  const re = /([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*"([^"]*)")?/g;
  let match;
  while ((match = re.exec(text)) !== null) {
    attrs.push([match[1], match[2] === undefined ? "" : decodeEntities(match[2])]);
  }
  return attrs;
}

function parseHtml(html, document) {
  const root = new Element("#document", document);
  const stack = [root];
  let index = 0;
  const appendText = (raw) => {
    const text = decodeEntities(raw);
    if (text.trim() === "") return;
    stack[stack.length - 1].append(new TextNode(text));
  };

  while (index < html.length) {
    const lt = html.indexOf("<", index);
    if (lt === -1) {
      appendText(html.slice(index));
      break;
    }
    if (lt > index) appendText(html.slice(index, lt));
    if (html.startsWith("<!--", lt)) {
      const end = html.indexOf("-->", lt + 4);
      index = end === -1 ? html.length : end + 3;
      continue;
    }
    if (html.startsWith("<!", lt)) {
      const end = html.indexOf(">", lt);
      index = end === -1 ? html.length : end + 1;
      continue;
    }
    const gt = html.indexOf(">", lt);
    if (gt === -1) break;
    const raw = html.slice(lt + 1, gt).trim();
    if (raw.startsWith("/")) {
      const closeTag = raw.slice(1).trim().toLowerCase();
      for (let k = stack.length - 1; k >= 1; k -= 1) {
        if (stack[k].tagName.toLowerCase() === closeTag) {
          stack.length = k;
          break;
        }
      }
      index = gt + 1;
      continue;
    }
    const selfClosing = raw.endsWith("/");
    const body = (selfClosing ? raw.slice(0, -1) : raw).trim();
    const spaceIndex = body.search(/\s/);
    const tag = (
      spaceIndex === -1 ? body : body.slice(0, spaceIndex)
    ).toLowerCase();
    const attrText = spaceIndex === -1 ? "" : body.slice(spaceIndex + 1);
    const el = new Element(tag, document);
    for (const [name, value] of parseAttributes(attrText)) {
      el.attributes.set(name, value);
      if (name === "value") el.value = value;
    }
    stack[stack.length - 1].append(el);
    if (tag === "html") document.documentElement = el;
    if (tag === "body") document.body = el;
    if (!selfClosing && !VOID_TAGS.has(tag)) stack.push(el);
    index = gt + 1;
  }
  document.activeElement = document.body;
}

// ---- Test harness ----------------------------------------------------------

function response(status, body, headers = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get(name) {
        const key = Object.keys(headers).find(
          (candidate) => candidate.toLowerCase() === String(name).toLowerCase()
        );
        return key === undefined ? null : String(headers[key]);
      },
    },
    async json() {
      return body;
    },
  };
}

function routeHandler(overrides = {}) {
  return async (url, method, call) => {
    const key = `${method} ${url}`;
    if (Object.prototype.hasOwnProperty.call(overrides, key)) {
      const value = overrides[key];
      return typeof value === "function" ? value(call) : value;
    }
    if (method === "GET" && url === "/api/products") {
      return response(200, { products: PRODUCTS });
    }
    if (method === "GET" && url === "/api/shop/session") {
      return response(200, SESSION_BODY);
    }
    if (method === "GET" && url === "/api/shop/orders") {
      return response(200, {
        orders: ORDER_HISTORY,
        count: ORDER_HISTORY.length,
      });
    }
    if (method === "POST" && url === "/api/shop/orders") {
      return response(200, {
        ok: true,
        order: {
          order_id: "006",
          items: [],
          total: 240,
          status: "pending",
          payment_status: "unpaid",
        },
      });
    }
    if (method === "POST" && url === "/api/orders") {
      return response(200, {
        ok: true,
        order: {
          order_id: "008",
          items: [],
          total: 120,
          status: "pending",
          payment_status: "unpaid",
        },
      });
    }
    if (method === "GET" && url.startsWith("/api/orders/")) {
      return response(200, {
        order_id: decodeURIComponent(url.split("/").pop()),
        status: "pending",
      });
    }
    throw new Error(`Unexpected fetch: ${key}`);
  };
}

function createApp({ telegram = null, handler = routeHandler(), storage = {} } = {}) {
  const document = new Document();
  parseHtml(HTML_SOURCE, document);

  const calls = [];
  const consoleErrors = [];
  const storageMap = new Map(Object.entries(storage));
  const localStorage = {
    getItem(key) {
      return storageMap.has(key) ? storageMap.get(key) : null;
    },
    setItem(key, value) {
      storageMap.set(key, String(value));
    },
    removeItem(key) {
      storageMap.delete(key);
    },
  };

  const intervals = new Map();
  let timerId = 0;
  const timers = {
    setInterval(fn, ms) {
      timerId += 1;
      const id = timerId;
      intervals.set(id, { id, fn, ms, cleared: false });
      return id;
    },
    clearInterval(id) {
      const timer = intervals.get(id);
      if (timer) timer.cleared = true;
    },
  };

  const readyCalls = { ready: 0, expand: 0 };
  const backButton = { calls: [], visible: false };
  const tgEvents = {};
  let tg = null;
  if (telegram) {
    tg = {
      initData: telegram.initData === undefined ? "signed-init-data" : telegram.initData,
      colorScheme: telegram.colorScheme || "light",
      ready() {
        readyCalls.ready += 1;
      },
      expand() {
        readyCalls.expand += 1;
      },
      onEvent(name, cb) {
        if (!tgEvents[name]) tgEvents[name] = [];
        tgEvents[name].push(cb);
      },
      BackButton: {
        show() {
          backButton.calls.push("show");
          backButton.visible = true;
        },
        hide() {
          backButton.calls.push("hide");
          backButton.visible = false;
        },
      },
    };
  }

  let fetchHandler = handler;
  const fetchCalls = [];
  async function fakeFetch(url, init = {}) {
    const method = (init && init.method) || "GET";
    const headers = Object.assign({}, (init && init.headers) || {});
    const call = {
      url: String(url),
      method,
      headers,
      body: init && init.body ? JSON.parse(init.body) : undefined,
    };
    fetchCalls.push(call);
    return fetchHandler(call.url, call.method, call);
  }

  let iconsHydrated = false;
  const sandbox = {
    document,
    window: null,
    globalThis: null,
    console: {
      log() {},
      warn() {},
      error(...args) {
        consoleErrors.push(args.map(String).join(" "));
      },
    },
    localStorage,
    fetch: fakeFetch,
    setInterval: timers.setInterval,
    clearInterval: timers.clearInterval,
    Telegram: tg ? { WebApp: tg } : undefined,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(SHOP_CORE_SOURCE, sandbox, { filename: "shop_core.js" });
  sandbox.ShopIcons = {
    svg() {
      return "<svg></svg>";
    },
    hydrate() {
      iconsHydrated = true;
    },
  };
  vm.runInContext(APP_SOURCE, sandbox, { filename: "app.js" });

  return {
    document,
    sandbox,
    calls: fetchCalls,
    intervals,
    tg,
    tgEvents,
    readyCalls,
    backButton,
    consoleErrors,
    getEl(id) {
      return document.getElementById(id);
    },
    click(el) {
      el.click();
    },
    setHandler(next) {
      fetchHandler = next;
    },
    storageSnapshot() {
      return Object.fromEntries(storageMap.entries());
    },
    iconsHydrated() {
      return iconsHydrated;
    },
    fireTelegramEvent(name, ...args) {
      for (const cb of tgEvents[name] || []) cb(...args);
    },
  };
}

async function flush(rounds = 8) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
}

function walkElements(root, visit) {
  for (const child of root.children) {
    if (child.nodeType !== 1) continue;
    visit(child);
    walkElements(child, visit);
  }
}

function findAll(root, predicate) {
  const out = [];
  walkElements(root, (el) => {
    if (predicate(el)) out.push(el);
  });
  return out;
}

const hasClass = (name) => (el) => el.classList.contains(name);

function buttonByText(root, text) {
  return (
    findAll(
      root,
      (el) => el.tagName === "BUTTON" && el.textContent.includes(text)
    )[0] || null
  );
}

function cardNames(app) {
  return findAll(app.getEl("catalog"), hasClass("card")).map((card) => {
    const name = findAll(card, hasClass("card-name"))[0];
    return name ? name.textContent : "";
  });
}

function cardByName(app, name) {
  return findAll(app.getEl("catalog"), hasClass("card")).find((card) => {
    const nameEl = findAll(card, hasClass("card-name"))[0];
    return nameEl && nameEl.textContent === name;
  });
}

function addButtonFor(app, name) {
  const card = cardByName(app, name);
  assert.ok(card, `card not found: ${name}`);
  return findAll(card, hasClass("add-to-cart"))[0];
}

function badgesFor(app, name) {
  const card = cardByName(app, name);
  assert.ok(card, `card not found: ${name}`);
  return findAll(card, hasClass("badge")).map((el) => el.textContent);
}

function chipByText(app, label) {
  return findAll(
    app.getEl("categories"),
    (el) => el.tagName === "BUTTON" && el.textContent === label
  )[0];
}

function fire(el, type, props = {}) {
  return el.dispatchEvent(makeEvent(type, props));
}

function setSearch(app, value) {
  const search = app.getEl("search");
  search.value = value;
  fire(search, "input");
}

function submitCheckout(app) {
  fire(app.getEl("checkout-form"), "submit");
}

function fillCheckout(app, name, phone, address) {
  app.getEl("customer-name").value = name;
  app.getEl("customer-phone").value = phone;
  app.getEl("customer-address").value = address;
}

function countCalls(app, method, url) {
  return app.calls.filter((call) => call.method === method && call.url === url)
    .length;
}

function lastCall(app, method, url) {
  const matching = app.calls.filter(
    (call) => call.method === method && call.url === url
  );
  return matching[matching.length - 1];
}

// ---- Tests -----------------------------------------------------------------

async function testTelegramCatalogAndCart() {
  const app = createApp({ telegram: { colorScheme: "dark" } });
  await flush();

  assert.strictEqual(countCalls(app, "GET", "/api/shop/session"), 1);
  assert.strictEqual(countCalls(app, "GET", "/api/products"), 1);
  const sessionCall = lastCall(app, "GET", "/api/shop/session");
  assert.strictEqual(
    sessionCall.headers["X-Telegram-Init-Data"],
    "signed-init-data"
  );
  assert.strictEqual(app.getEl("shop-tabs").hidden, false);
  assert.strictEqual(app.readyCalls.ready, 1);
  assert.strictEqual(app.readyCalls.expand, 1);
  assert.strictEqual(app.iconsHydrated(), true);
  assert.strictEqual(app.document.documentElement.dataset.theme, "dark");
  assert.ok(app.getEl("header-subtitle").textContent.includes("Hi, Sokha!"));
  assert.ok(
    app.getEl("checkout-identity").textContent.includes(
      "Ordering as Sokha Chan."
    )
  );
  assert.strictEqual(app.getEl("checkout-identity").hidden, false);
  assert.strictEqual(app.getEl("customer-name").value, "Sokha Chan");
  assert.strictEqual(app.getEl("customer-phone").value, "012345678");
  assert.strictEqual(app.getEl("customer-address").value, "Phnom Penh");
  assert.strictEqual(app.getEl("orders-count").textContent, "2");
  assert.strictEqual(app.getEl("orders-count").hidden, false);

  // Catalog cards, prices, placeholders, image handling and stock badges.
  assert.deepStrictEqual(cardNames(app), [
    "Nike Air Zoom size 42",
    "Adidas Ultraboost",
    "Sandal",
  ]);
  assert.strictEqual(app.getEl("status").textContent, "3 products");
  assert.strictEqual(app.getEl("catalog").getAttribute("aria-busy"), "false");
  assert.deepStrictEqual(
    findAll(app.getEl("categories"), (el) => el.tagName === "BUTTON").map(
      (el) => el.textContent
    ),
    ["All", "accessories", "shoes"]
  );
  assert.ok(chipByText(app, "All").classList.contains("active"));
  assert.strictEqual(chipByText(app, "All").getAttribute("aria-pressed"), "true");

  assert.deepStrictEqual(badgesFor(app, "Nike Air Zoom size 42"), [
    "shoes",
    "Only 2 left",
  ]);
  assert.deepStrictEqual(badgesFor(app, "Adidas Ultraboost"), [
    "shoes",
    "Only 1 left",
  ]);
  assert.deepStrictEqual(badgesFor(app, "Sandal"), [
    "accessories",
    "Out of stock",
  ]);
  const placeholders = findAll(
    app.getEl("catalog"),
    hasClass("card-placeholder")
  );
  assert.strictEqual(placeholders.length, 2);
  for (const placeholder of placeholders) {
    assert.ok(placeholder.textContent.includes("No image"));
  }
  assert.strictEqual(
    findAll(app.getEl("catalog"), hasClass("card-placeholder-text")).length,
    2
  );
  let images = findAll(
    app.getEl("catalog"),
    (el) => el.tagName === "IMG"
  );
  assert.strictEqual(images.length, 1);
  assert.strictEqual(images[0].src, "https://example.com/adidas.jpg");
  assert.strictEqual(images[0].alt, "Adidas Ultraboost");
  assert.strictEqual(images[0].loading, "lazy");
  assert.strictEqual(images[0].decoding, "async");
  assert.ok(cardByName(app, "Nike Air Zoom size 42").textContent.includes("$120.00"));
  assert.ok(cardByName(app, "Sandal").textContent.includes("$20.00"));
  // Failed image falls back to the "No image" placeholder.
  images[0].dispatchEvent(makeEvent("error"));
  assert.strictEqual(
    findAll(app.getEl("catalog"), (el) => el.tagName === "IMG").length,
    0
  );
  assert.strictEqual(
    findAll(app.getEl("catalog"), hasClass("card-placeholder")).length,
    3
  );

  // Search, clear button, Escape and "no matching products" state.
  const search = app.getEl("search");
  const searchClear = app.getEl("search-clear");
  assert.strictEqual(searchClear.hidden, true);
  setSearch(app, "nike");
  assert.deepStrictEqual(cardNames(app), ["Nike Air Zoom size 42"]);
  assert.strictEqual(app.getEl("status").textContent, "1 product");
  assert.strictEqual(searchClear.hidden, false);
  setSearch(app, "zzz");
  assert.deepStrictEqual(cardNames(app), []);
  assert.strictEqual(app.getEl("status").textContent, "0 products");
  let stateCard = findAll(app.getEl("catalog"), hasClass("message-card"))[0];
  assert.ok(stateCard && stateCard.classList.contains("catalog-state"));
  assert.ok(stateCard.textContent.includes("No matching products"));
  assert.ok(stateCard.textContent.includes("Try a different keyword"));
  const clearFiltersButton = buttonByText(app.getEl("catalog"), "Clear filters");
  assert.ok(clearFiltersButton);
  app.click(clearFiltersButton);
  assert.strictEqual(search.value, "");
  assert.strictEqual(searchClear.hidden, true);
  assert.deepStrictEqual(cardNames(app), [
    "Nike Air Zoom size 42",
    "Adidas Ultraboost",
    "Sandal",
  ]);
  assert.strictEqual(app.getEl("status").textContent, "3 products");

  setSearch(app, "adidas");
  assert.deepStrictEqual(cardNames(app), ["Adidas Ultraboost"]);
  fire(search, "keydown", { key: "Escape" });
  assert.strictEqual(search.value, "");
  assert.strictEqual(app.getEl("status").textContent, "3 products");

  setSearch(app, "sandal");
  assert.deepStrictEqual(cardNames(app), ["Sandal"]);
  assert.strictEqual(searchClear.hidden, false);
  app.click(searchClear);
  assert.strictEqual(search.value, "");
  assert.strictEqual(searchClear.hidden, true);
  assert.strictEqual(app.getEl("status").textContent, "3 products");

  // Category filters + combination with search.
  app.click(chipByText(app, "shoes"));
  assert.deepStrictEqual(cardNames(app), [
    "Nike Air Zoom size 42",
    "Adidas Ultraboost",
  ]);
  assert.strictEqual(app.getEl("status").textContent, "2 products");
  assert.ok(chipByText(app, "shoes").classList.contains("active"));
  assert.strictEqual(
    chipByText(app, "shoes").getAttribute("aria-pressed"),
    "true"
  );
  app.click(chipByText(app, "accessories"));
  assert.deepStrictEqual(cardNames(app), ["Sandal"]);
  assert.strictEqual(app.getEl("status").textContent, "1 product");
  setSearch(app, "nike");
  assert.deepStrictEqual(cardNames(app), []);
  assert.ok(
    findAll(app.getEl("catalog"), hasClass("message-card"))[0].textContent.includes(
      "No matching products"
    )
  );
  app.click(buttonByText(app.getEl("catalog"), "Clear filters"));
  assert.strictEqual(search.value, "");
  assert.strictEqual(app.getEl("status").textContent, "3 products");
  assert.ok(chipByText(app, "All").classList.contains("active"));
  app.click(chipByText(app, "shoes"));
  app.click(chipByText(app, "All"));
  assert.strictEqual(app.getEl("status").textContent, "3 products");

  // Add to cart with stock clamping.
  const nikeAdd = addButtonFor(app, "Nike Air Zoom size 42");
  const adidasAdd = addButtonFor(app, "Adidas Ultraboost");
  const sandalAdd = addButtonFor(app, "Sandal");
  assert.strictEqual(sandalAdd.disabled, true);
  assert.strictEqual(sandalAdd.textContent, "Out of stock");
  app.click(nikeAdd);
  assert.strictEqual(app.getEl("cart-count").textContent, "1");
  assert.strictEqual(app.getEl("cart-count").hidden, false);
  assert.strictEqual(nikeAdd.disabled, false);
  app.click(nikeAdd);
  assert.strictEqual(app.getEl("cart-count").textContent, "2");
  assert.strictEqual(nikeAdd.disabled, true);
  assert.strictEqual(nikeAdd.textContent, "All 2 in cart");
  app.click(nikeAdd);
  assert.strictEqual(app.getEl("cart-count").textContent, "2");
  app.click(adidasAdd);
  assert.strictEqual(app.getEl("cart-count").textContent, "3");
  assert.strictEqual(adidasAdd.disabled, true);
  assert.strictEqual(adidasAdd.textContent, "All 1 in cart");
  app.click(sandalAdd);
  assert.strictEqual(app.getEl("cart-count").textContent, "3");

  const cartItems = findAll(app.getEl("cart-items"), hasClass("cart-item"));
  assert.strictEqual(cartItems.length, 2);
  assert.ok(cartItems[0].textContent.includes("Nike Air Zoom size 42"));
  assert.ok(cartItems[0].textContent.includes("$120.00 each · $240.00"));
  assert.ok(cartItems[1].textContent.includes("Adidas Ultraboost"));
  assert.ok(cartItems[1].textContent.includes("$140.00 each · $140.00"));
  assert.strictEqual(app.getEl("cart-total").textContent, "$380.00");

  // Dialog open/focus/body scroll lock/back button.
  app.getEl("cart-toggle").focus();
  app.click(app.getEl("cart-toggle"));
  const cartPanel = app.getEl("cart-panel");
  assert.strictEqual(cartPanel.hidden, false);
  assert.strictEqual(app.getEl("cart-backdrop").hidden, false);
  assert.ok(app.document.body.classList.contains("cart-open"));
  assert.strictEqual(
    app.getEl("cart-toggle").getAttribute("aria-expanded"),
    "true"
  );
  assert.strictEqual(app.document.activeElement, app.getEl("cart-close"));
  assert.strictEqual(app.backButton.visible, true);

  // Focus trap via Tab / Shift+Tab.
  const focusables = cartPanel
    .querySelectorAll(
      "button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href]"
    )
    .filter((el) => !el.hidden && el.getClientRects().length > 0);
  assert.ok(focusables.length >= 2);
  const firstFocusable = focusables[0];
  const lastFocusable = focusables[focusables.length - 1];
  assert.strictEqual(firstFocusable, app.getEl("cart-close"));
  fire(app.document, "keydown", { key: "Tab", shiftKey: true });
  assert.strictEqual(app.document.activeElement, lastFocusable);
  fire(app.document, "keydown", { key: "Tab", shiftKey: false });
  assert.strictEqual(app.document.activeElement, firstFocusable);

  // Escape closes and restores focus.
  fire(app.document, "keydown", { key: "Escape" });
  assert.strictEqual(cartPanel.hidden, true);
  assert.strictEqual(app.getEl("cart-backdrop").hidden, true);
  assert.strictEqual(app.document.body.classList.contains("cart-open"), false);
  assert.strictEqual(
    app.getEl("cart-toggle").getAttribute("aria-expanded"),
    "false"
  );
  assert.strictEqual(app.document.activeElement, app.getEl("cart-toggle"));
  assert.strictEqual(app.backButton.visible, false);

  // Reopen for client-side validation, server errors and successful order.
  app.click(app.getEl("cart-toggle"));
  fillCheckout(app, "", "012345678", "Phnom Penh");
  submitCheckout(app);
  await flush();
  assert.strictEqual(app.getEl("checkout-error").hidden, false);
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Please enter your name."
  );
  assert.strictEqual(countCalls(app, "POST", "/api/shop/orders"), 0);

  fillCheckout(app, "Sokha Chan", "", "Phnom Penh");
  submitCheckout(app);
  await flush();
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Please enter your phone number."
  );

  fillCheckout(app, "Sokha Chan", "abc", "Phnom Penh");
  submitCheckout(app);
  await flush();
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Please enter a valid phone number."
  );

  fillCheckout(app, "Sokha Chan", "012345678", "");
  submitCheckout(app);
  await flush();
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Please enter your delivery address."
  );
  assert.strictEqual(countCalls(app, "POST", "/api/shop/orders"), 0);
  assert.strictEqual(app.getEl("place-order").disabled, false);

  // Server stock conflict (409).
  fillCheckout(app, "Sokha Chan", "012345678", "Phnom Penh");
  app.setHandler(
    routeHandler({
      "POST /api/shop/orders": () =>
        response(409, { detail: "Not enough stock for Sandal" }),
    })
  );
  submitCheckout(app);
  await flush();
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Not enough stock for Sandal."
  );
  assert.strictEqual(app.getEl("place-order").disabled, false);
  assert.strictEqual(app.getEl("place-order").textContent, "Place order");
  assert.strictEqual(app.getEl("order-result").hidden, true);
  assert.strictEqual(cartPanel.hidden, false);
  assert.strictEqual(app.getEl("cart-count").textContent, "3");

  // Rate limit with Khmer server detail and Retry-After stays English-only.
  app.setHandler(
    routeHandler({
      "POST /api/shop/orders": () =>
        response(429, { detail: KHMER_DETAIL }, { "Retry-After": "30" }),
    })
  );
  submitCheckout(app);
  await flush();
  assert.strictEqual(
    app.getEl("checkout-error").textContent,
    "Too many order attempts. Please wait 30 seconds and try again."
  );
  assert.strictEqual(
    /[\u1780-\u17FF]/.test(app.getEl("checkout-error").textContent),
    false
  );

  // Expired Telegram session.
  app.setHandler(
    routeHandler({
      "POST /api/shop/orders": () =>
        response(401, { detail: "Invalid init data" }),
    })
  );
  submitCheckout(app);
  await flush();
  assert.ok(
    app.getEl("checkout-error").textContent.includes("Telegram session expired")
  );

  // Successful checkout.
  app.setHandler(routeHandler());
  const productCallsBeforeOrder = countCalls(app, "GET", "/api/products");
  submitCheckout(app);
  await flush();
  const post = lastCall(app, "POST", "/api/shop/orders");
  assert.deepStrictEqual(post.body, {
    name: "Sokha Chan",
    phone: "012345678",
    address: "Phnom Penh",
    items: [
      { product_id: "001", qty: 2 },
      { product_id: "002", qty: 1 },
    ],
  });
  assert.strictEqual(post.headers["Content-Type"], "application/json");
  assert.strictEqual(
    post.headers["X-Telegram-Init-Data"],
    "signed-init-data"
  );
  assert.strictEqual(app.getEl("checkout-error").hidden, true);
  assert.strictEqual(app.getEl("order-result").hidden, false);
  assert.strictEqual(app.getEl("checkout-form").hidden, true);
  assert.strictEqual(app.getEl("cart-items").hidden, true);
  assert.ok(
    app
      .getEl("order-result-text")
      .textContent.includes("Order #006 — total $240.00.")
  );
  assert.strictEqual(
    app.getEl("order-status").textContent,
    "Waiting for shop confirmation"
  );
  assert.strictEqual(app.getEl("order-view-orders").hidden, false);
  assert.strictEqual(app.getEl("orders-count").textContent, "3");
  assert.strictEqual(app.getEl("cart-count").hidden, true);
  assert.strictEqual(app.storageSnapshot().shop_cart, "[]");
  assert.strictEqual(countCalls(app, "GET", "/api/products"), productCallsBeforeOrder + 1);
  assert.strictEqual(app.intervals.size, 1);
  const poll = [...app.intervals.values()][0];
  assert.strictEqual(poll.ms, 5000);

  // Polling: pending keeps the timer; confirmed updates status and stops.
  let orderPolls = 0;
  app.setHandler(
    routeHandler({
      "GET /api/orders/006": () => {
        orderPolls += 1;
        return response(200, {
          order_id: "006",
          status: orderPolls === 1 ? "pending" : "confirmed",
        });
      },
    })
  );
  await poll.fn();
  await flush();
  assert.strictEqual(
    app.getEl("order-status").textContent,
    "Waiting for shop confirmation"
  );
  assert.strictEqual(poll.cleared, false);
  const productCallsBeforeConfirm = countCalls(app, "GET", "/api/products");
  await poll.fn();
  await flush();
  assert.strictEqual(
    app.getEl("order-status").textContent,
    "Confirmed — your order is being prepared"
  );
  assert.strictEqual(
    app.getEl("order-status").className,
    "order-status order-status-confirmed"
  );
  assert.strictEqual(poll.cleared, true);
  assert.strictEqual(
    countCalls(app, "GET", "/api/products"),
    productCallsBeforeConfirm + 1
  );

  // Reset order closes the dialog and clears the result view.
  app.click(app.getEl("order-new"));
  assert.strictEqual(cartPanel.hidden, true);
  assert.strictEqual(app.getEl("order-result").hidden, true);
  assert.strictEqual(app.getEl("cart-empty").hidden, false);
  assert.strictEqual(app.getEl("cart-items").hidden, true);
  assert.strictEqual(app.getEl("checkout-form").hidden, true);
  assert.strictEqual(app.getEl("cart-count").hidden, true);
  assert.strictEqual(app.getEl("cart-total").textContent, "$0.00");
  assert.strictEqual(app.document.body.classList.contains("cart-open"), false);
  assert.ok([...app.intervals.values()].every((timer) => timer.cleared));

  // Orders history tab: loading skeleton, cards, badges, dates, items.
  let resolveOrders;
  const pendingOrders = new Promise((resolve) => {
    resolveOrders = resolve;
  });
  let ordersRequests = 0;
  app.setHandler(
    routeHandler({
      "GET /api/shop/orders": () => {
        ordersRequests += 1;
        return pendingOrders;
      },
    })
  );
  app.click(app.getEl("tab-orders"));
  await Promise.resolve();
  assert.strictEqual(app.getEl("shop-view").hidden, true);
  assert.strictEqual(app.getEl("orders-view").hidden, false);
  assert.strictEqual(
    app.getEl("tab-orders").getAttribute("aria-selected"),
    "true"
  );
  assert.strictEqual(
    app.getEl("tab-shop").getAttribute("aria-selected"),
    "false"
  );
  assert.strictEqual(app.backButton.visible, true);
  assert.strictEqual(
    app.getEl("orders-status").textContent,
    "Loading your orders…"
  );
  assert.strictEqual(
    findAll(app.getEl("orders-list"), hasClass("skeleton-order")).length,
    2
  );
  resolveOrders(
    response(200, { orders: ORDER_HISTORY, count: ORDER_HISTORY.length })
  );
  await flush();
  const orderCards = findAll(app.getEl("orders-list"), hasClass("order-card"));
  assert.strictEqual(orderCards.length, 3);
  assert.strictEqual(app.getEl("orders-status").textContent, "3 orders");
  assert.strictEqual(app.getEl("orders-count").textContent, "3");
  assert.strictEqual(app.getEl("orders-count").hidden, false);
  assert.strictEqual(app.getEl("orders-refresh").disabled, false);

  assert.ok(orderCards[0].textContent.includes("Order #003"));
  assert.ok(orderCards[0].textContent.includes("Confirmed"));
  assert.ok(orderCards[0].textContent.includes("Paid"));
  assert.ok(orderCards[0].textContent.includes("Jan 2, 2020"));
  assert.ok(orderCards[0].textContent.includes("Sandal × 2"));
  assert.ok(orderCards[0].textContent.includes("$40.00"));
  assert.deepStrictEqual(
    findAll(orderCards[0], hasClass("badge")).map((el) => el.textContent),
    ["Confirmed", "Paid"]
  );

  assert.ok(orderCards[1].textContent.includes("Order #001"));
  assert.ok(orderCards[1].textContent.includes("Rejected"));
  assert.ok(orderCards[1].textContent.includes("Jan 1, 2020"));
  assert.ok(orderCards[1].textContent.includes("Nike Air Zoom size 42 × 1"));
  assert.ok(orderCards[1].textContent.includes("$120.00"));
  assert.deepStrictEqual(
    findAll(orderCards[1], hasClass("badge")).map((el) => el.textContent),
    ["Rejected"]
  );

  assert.ok(orderCards[2].textContent.includes("Order #005"));
  assert.ok(orderCards[2].textContent.includes("Waiting for confirmation"));
  assert.ok(orderCards[2].textContent.includes("bad-date"));
  assert.ok(orderCards[2].textContent.includes("$20.00"));
  assert.strictEqual(
    findAll(orderCards[2], hasClass("order-card-items")).length,
    0
  );
  assert.deepStrictEqual(
    findAll(orderCards[2], hasClass("badge")).map((el) => el.textContent),
    ["Waiting for confirmation"]
  );

  // Telegram theme event updates the root theme.
  app.tg.colorScheme = "light";
  app.fireTelegramEvent("themeChanged");
  assert.strictEqual(app.document.documentElement.dataset.theme, "light");

  // Back button returns from orders to shop, then closes the cart.
  app.fireTelegramEvent("backButtonClicked");
  assert.strictEqual(app.getEl("shop-view").hidden, false);
  assert.strictEqual(app.getEl("orders-view").hidden, true);
  assert.strictEqual(
    app.getEl("tab-shop").getAttribute("aria-selected"),
    "true"
  );
  assert.strictEqual(app.backButton.visible, false);
  app.click(app.getEl("cart-toggle"));
  assert.strictEqual(app.getEl("cart-panel").hidden, false);
  assert.strictEqual(app.backButton.visible, true);
  app.fireTelegramEvent("backButtonClicked");
  assert.strictEqual(app.getEl("cart-panel").hidden, true);
  assert.strictEqual(app.backButton.visible, false);
  assert.ok(ordersRequests >= 1);
  assert.strictEqual(app.consoleErrors.length, 0, app.consoleErrors.join("\n"));
  console.log("ok: Telegram catalog, search, cart, checkout, polling and orders");
}

async function testCartClampAndPersistence() {
  const app = createApp({
    telegram: {},
    storage: {
      shop_cart: JSON.stringify([
        { product_id: "001", qty: 5 },
        { product_id: "010", qty: 1 },
        { product_id: "999", qty: 2 },
        { product_id: "002", qty: 0 },
      ]),
    },
  });
  await flush();
  assert.strictEqual(app.getEl("cart-count").textContent, "2");
  assert.strictEqual(
    app.storageSnapshot().shop_cart,
    JSON.stringify([{ product_id: "001", qty: 2 }])
  );
  const nikeAdd = addButtonFor(app, "Nike Air Zoom size 42");
  assert.strictEqual(nikeAdd.disabled, true);
  assert.strictEqual(nikeAdd.textContent, "All 2 in cart");
  app.click(app.getEl("cart-toggle"));
  assert.strictEqual(app.getEl("cart-total").textContent, "$240.00");
  const items = findAll(app.getEl("cart-items"), hasClass("cart-item"));
  assert.strictEqual(items.length, 1);
  assert.ok(items[0].textContent.includes("Nike Air Zoom size 42"));
  assert.strictEqual(app.getEl("cart-empty").hidden, true);
  assert.strictEqual(app.getEl("checkout-form").hidden, false);
  console.log("ok: persisted cart is clamped to stock and drops unavailable items");
}

async function testViewOrdersButton() {
  const app = createApp({ telegram: {} });
  await flush();
  app.click(addButtonFor(app, "Nike Air Zoom size 42"));
  app.click(app.getEl("cart-toggle"));
  submitCheckout(app);
  await flush();
  assert.strictEqual(app.getEl("order-result").hidden, false);
  app.click(app.getEl("order-view-orders"));
  await flush();
  assert.strictEqual(app.getEl("cart-panel").hidden, true);
  assert.strictEqual(app.document.body.classList.contains("cart-open"), false);
  assert.strictEqual(app.getEl("shop-view").hidden, true);
  assert.strictEqual(app.getEl("orders-view").hidden, false);
  assert.strictEqual(countCalls(app, "GET", "/api/shop/orders"), 1);
  assert.strictEqual(
    findAll(app.getEl("orders-list"), hasClass("order-card")).length,
    3
  );
  console.log("ok: order result 'View my orders' closes cart and opens history");
}

async function testOrdersEmptyAndErrorStates() {
  // Empty history.
  const emptyApp = createApp({
    telegram: {},
    handler: routeHandler({
      "GET /api/shop/session": () =>
        response(200, {
          user: { id: 999, first_name: "New", last_name: "User" },
          profile: { name: "New User", phone: "", address: "" },
          orders_count: 0,
        }),
      "GET /api/shop/orders": () => response(200, { orders: [], count: 0 }),
    }),
  });
  await flush();
  assert.strictEqual(emptyApp.getEl("orders-count").hidden, true);
  emptyApp.click(emptyApp.getEl("tab-orders"));
  await flush();
  assert.strictEqual(emptyApp.getEl("orders-status").textContent, "No orders yet");
  const emptyCard = findAll(
    emptyApp.getEl("orders-list"),
    hasClass("message-card")
  )[0];
  assert.ok(emptyCard);
  assert.ok(
    emptyCard.textContent.includes(
      "Orders you place from this Telegram account will appear here."
    )
  );
  assert.strictEqual(
    findAll(emptyApp.getEl("orders-list"), hasClass("order-card")).length,
    0
  );
  assert.strictEqual(emptyApp.getEl("orders-refresh").disabled, false);

  // Load error with Try again recovery.
  let orderRequests = 0;
  const retryApp = createApp({
    telegram: {},
    handler: routeHandler({
      "GET /api/shop/orders": () => {
        orderRequests += 1;
        return orderRequests === 1
          ? response(500, { detail: "boom" })
          : response(200, { orders: ORDER_HISTORY.slice(0, 1), count: 1 });
      },
    }),
  });
  await flush();
  retryApp.click(retryApp.getEl("tab-orders"));
  await flush();
  assert.strictEqual(orderRequests, 1);
  let errorCard = findAll(
    retryApp.getEl("orders-list"),
    hasClass("message-card")
  )[0];
  assert.ok(errorCard.classList.contains("error"));
  assert.ok(
    errorCard.textContent.includes("Could not load your orders. Please try again.")
  );
  const tryAgain = buttonByText(retryApp.getEl("orders-list"), "Try again");
  assert.ok(tryAgain);
  retryApp.click(tryAgain);
  await flush();
  assert.strictEqual(orderRequests, 2);
  assert.strictEqual(retryApp.getEl("orders-status").textContent, "1 order");
  assert.strictEqual(
    findAll(retryApp.getEl("orders-list"), hasClass("order-card")).length,
    1
  );
  assert.strictEqual(retryApp.getEl("orders-count").textContent, "1");
  assert.strictEqual(retryApp.getEl("orders-count").hidden, false);

  // 401 on history shows the session message without a retry button.
  const unauthorizedApp = createApp({
    telegram: {},
    handler: routeHandler({
      "GET /api/shop/orders": () =>
        response(401, { detail: "Invalid init data" }),
    }),
  });
  await flush();
  unauthorizedApp.click(unauthorizedApp.getEl("tab-orders"));
  await flush();
  errorCard = findAll(
    unauthorizedApp.getEl("orders-list"),
    hasClass("message-card")
  )[0];
  assert.ok(errorCard.classList.contains("error"));
  assert.ok(
    errorCard.textContent.includes(
      "Your Telegram session could not be verified. Close and reopen the Shop from Telegram to see your orders."
    )
  );
  assert.strictEqual(
    buttonByText(unauthorizedApp.getEl("orders-list"), "Try again"),
    null
  );

  // 401 on session shows the auth banner; Retry recovers.
  let sessionRequests = 0;
  const sessionApp = createApp({
    telegram: {},
    handler: routeHandler({
      "GET /api/shop/session": () => {
        sessionRequests += 1;
        return sessionRequests === 1
          ? response(401, { detail: "Invalid init data" })
          : response(200, SESSION_BODY);
      },
    }),
  });
  await flush();
  assert.strictEqual(sessionRequests, 1);
  assert.strictEqual(sessionApp.getEl("auth-banner").hidden, false);
  assert.ok(
    sessionApp
      .getEl("auth-banner-text")
      .textContent.includes("Your Telegram session could not be verified.")
  );
  assert.strictEqual(sessionApp.getEl("auth-retry").disabled, false);
  sessionApp.click(sessionApp.getEl("auth-retry"));
  await flush();
  assert.strictEqual(sessionRequests, 2);
  assert.strictEqual(sessionApp.getEl("auth-banner").hidden, true);
  assert.ok(
    sessionApp.getEl("header-subtitle").textContent.includes("Hi, Sokha!")
  );
  console.log("ok: orders empty/error/401 states and session banner retry");
}

async function testBackgroundRefreshError() {
  const app = createApp({ telegram: {} });
  await flush();
  app.click(addButtonFor(app, "Nike Air Zoom size 42"));
  app.click(app.getEl("cart-toggle"));
  submitCheckout(app);
  await flush();
  const poll = [...app.intervals.values()][0];
  assert.ok(poll);

  app.setHandler(async (url, method) => {
    if (method === "GET" && url === "/api/orders/006") {
      return response(200, { order_id: "006", status: "confirmed" });
    }
    if (method === "GET" && url === "/api/products") {
      return response(500, { detail: "boom" });
    }
    throw new Error(`Unexpected fetch: ${method} ${url}`);
  });
  await poll.fn();
  await flush();
  const status = app.getEl("status");
  assert.ok(status.classList.contains("error"));
  assert.ok(
    status
      .textContent.includes("Could not load the catalog. Please try again.")
  );
  const retry = buttonByText(status, "Retry");
  assert.ok(retry);
  // Previous cards remain visible while the refresh error is shown inline.
  assert.strictEqual(
    findAll(app.getEl("catalog"), hasClass("card")).length,
    3
  );
  assert.strictEqual(app.getEl("catalog").getAttribute("aria-busy"), "false");

  app.setHandler(routeHandler());
  app.click(retry);
  await flush();
  assert.strictEqual(status.classList.contains("error"), false);
  assert.strictEqual(status.textContent, "3 products");
  assert.strictEqual(app.getEl("orders-status").textContent, "");
  console.log("ok: background catalog refresh failure is inline and retryable");
}

async function testCatalogLoadingSkeletonAndEmptyState() {
  // Loading skeleton before the first response arrives.
  let resolveProducts;
  const pending = new Promise((resolve) => {
    resolveProducts = resolve;
  });
  const loadingApp = createApp({
    telegram: null,
    handler: routeHandler({
      "GET /api/products": () => pending,
    }),
  });
  assert.strictEqual(loadingApp.getEl("status").textContent, "Loading catalog…");
  assert.strictEqual(
    loadingApp.getEl("catalog").getAttribute("aria-busy"),
    "true"
  );
  assert.strictEqual(
    findAll(loadingApp.getEl("catalog"), hasClass("skeleton-card")).length,
    6
  );
  assert.ok(
    findAll(loadingApp.getEl("catalog"), hasClass("skeleton-line")).length > 0
  );
  resolveProducts(response(200, { products: PRODUCTS }));
  await flush();
  assert.strictEqual(loadingApp.getEl("status").textContent, "3 products");
  assert.strictEqual(
    findAll(loadingApp.getEl("catalog"), hasClass("skeleton-card")).length,
    0
  );
  assert.strictEqual(
    loadingApp.getEl("catalog").getAttribute("aria-busy"),
    "false"
  );

  // Empty catalog state.
  const emptyApp = createApp({
    telegram: null,
    handler: routeHandler({
      "GET /api/products": () => response(200, { products: [] }),
    }),
  });
  await flush();
  assert.strictEqual(emptyApp.getEl("status").textContent, "0 products");
  assert.deepStrictEqual(cardNames(emptyApp), []);
  const emptyCard = findAll(
    emptyApp.getEl("catalog"),
    hasClass("message-card")
  )[0];
  assert.ok(emptyCard && emptyCard.classList.contains("catalog-state"));
  assert.ok(emptyCard.textContent.includes("No products yet"));
  assert.ok(
    emptyCard.textContent.includes(
      "New products will appear here as soon as the shop adds them."
    )
  );
  assert.deepStrictEqual(
    findAll(emptyApp.getEl("categories"), (el) => el.tagName === "BUTTON").map(
      (el) => el.textContent
    ),
    ["All"]
  );
  console.log("ok: catalog loading skeletons and empty-catalog state");
}

async function testBrowserFallback() {
  const app = createApp({ telegram: null });
  await flush();

  assert.strictEqual(app.getEl("shop-tabs").hidden, true);
  assert.strictEqual(app.getEl("auth-banner").hidden, true);
  assert.strictEqual(app.getEl("orders-count").hidden, true);
  assert.strictEqual(countCalls(app, "GET", "/api/shop/session"), 0);
  assert.strictEqual(countCalls(app, "GET", "/api/shop/orders"), 0);
  assert.strictEqual(
    app.getEl("header-subtitle").textContent,
    "Products, prices and stock — live from the shop."
  );
  assert.strictEqual(app.getEl("checkout-identity").hidden, true);
  assert.deepStrictEqual(cardNames(app), [
    "Nike Air Zoom size 42",
    "Adidas Ultraboost",
    "Sandal",
  ]);
  assert.strictEqual(app.getEl("status").textContent, "3 products");
  assert.strictEqual(
    /[\u1780-\u17FF]/.test(app.document.body.textContent),
    false
  );

  app.click(addButtonFor(app, "Nike Air Zoom size 42"));
  app.click(app.getEl("cart-toggle"));
  assert.strictEqual(app.getEl("customer-name").value, "");
  assert.strictEqual(app.getEl("customer-phone").value, "");
  assert.strictEqual(app.getEl("customer-address").value, "");
  fillCheckout(app, "Web Buyer", "098 111 222", "Siem Reap");
  submitCheckout(app);
  await flush();

  assert.strictEqual(countCalls(app, "POST", "/api/orders"), 1);
  assert.strictEqual(countCalls(app, "POST", "/api/shop/orders"), 0);
  const post = lastCall(app, "POST", "/api/orders");
  assert.strictEqual(post.headers["X-Telegram-Init-Data"], undefined);
  assert.deepStrictEqual(post.body, {
    name: "Web Buyer",
    phone: "098 111 222",
    address: "Siem Reap",
    items: [{ product_id: "001", qty: 1 }],
  });
  assert.strictEqual(app.getEl("order-result").hidden, false);
  assert.ok(
    app
      .getEl("order-result-text")
      .textContent.includes("Order #008 — total $120.00.")
  );
  assert.strictEqual(app.getEl("order-view-orders").hidden, true);
  assert.strictEqual(app.getEl("orders-count").hidden, true);
  assert.ok(app.document.body.classList.contains("cart-open"));
  assert.strictEqual(app.intervals.size, 1);
  assert.strictEqual(
    /[\u1780-\u17FF]/.test(app.document.body.textContent),
    false
  );

  app.click(app.getEl("order-new"));
  assert.strictEqual(app.getEl("cart-panel").hidden, true);
  assert.strictEqual(app.getEl("order-result").hidden, true);
  assert.strictEqual(app.document.body.classList.contains("cart-open"), false);
  assert.ok([...app.intervals.values()].every((timer) => timer.cleared));
  assert.strictEqual(app.consoleErrors.length, 0, app.consoleErrors.join("\n"));
  console.log("ok: browser fallback uses public endpoints and English-only UI");

  // Initial catalog load error card with Retry recovery.
  let productRequests = 0;
  const errorApp = createApp({
    telegram: null,
    handler: routeHandler({
      "GET /api/products": () => {
        productRequests += 1;
        return productRequests === 1
          ? response(500, { detail: "boom" })
          : response(200, { products: PRODUCTS });
      },
    }),
  });
  await flush();
  assert.strictEqual(productRequests, 1);
  const errorCard = findAll(
    errorApp.getEl("catalog"),
    hasClass("message-card")
  )[0];
  assert.ok(errorCard && errorCard.classList.contains("error"));
  assert.ok(errorCard.classList.contains("catalog-state"));
  assert.strictEqual(errorCard.getAttribute("role"), "alert");
  assert.ok(
    errorCard.textContent.includes(
      "Could not load the catalog. Please try again."
    )
  );
  assert.strictEqual(errorApp.getEl("status").textContent, "");
  const retry = buttonByText(errorApp.getEl("catalog"), "Retry");
  assert.ok(retry);
  assert.deepStrictEqual(cardNames(errorApp), []);
  errorApp.click(retry);
  await flush();
  assert.strictEqual(productRequests, 2);
  assert.deepStrictEqual(cardNames(errorApp), [
    "Nike Air Zoom size 42",
    "Adidas Ultraboost",
    "Sandal",
  ]);
  assert.strictEqual(errorApp.getEl("status").textContent, "3 products");
  console.log("ok: initial catalog error card recovers via Retry");
}

async function main() {
  await testTelegramCatalogAndCart();
  await testCartClampAndPersistence();
  await testViewOrdersButton();
  await testOrdersEmptyAndErrorStates();
  await testBackgroundRefreshError();
  await testCatalogLoadingSkeletonAndEmptyState();
  await testBrowserFallback();
  console.log("\nAll shop app tests passed");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
