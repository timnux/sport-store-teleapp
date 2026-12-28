import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, api, getInitData, initTelegram } from "./api";
import AlertsTab from "./tabs/AlertsTab";
import CustomersTab from "./tabs/CustomersTab";
import OrdersTab from "./tabs/OrdersTab";
import OverviewTab from "./tabs/OverviewTab";
import ProductsTab from "./tabs/ProductsTab";

const TABS = [
  { id: "overview", label: "Overview", icon: "📊" },
  { id: "orders", label: "Orders", icon: "🧾" },
  { id: "products", label: "Products", icon: "📦" },
  { id: "customers", label: "Customers", icon: "👥" },
  { id: "alerts", label: "Alerts", icon: "🔔" },
];

export default function App() {
  const [boot, setBoot] = useState({ status: "loading", user: null, message: "" });
  const [tab, setTab] = useState("overview");
  const [toast, setToast] = useState(null);
  const timerRef = useRef(null);

  useEffect(() => {
    initTelegram();
    let cancelled = false;
    (async () => {
      if (!getInitData()) {
        if (!cancelled) {
          setBoot({
            status: "error",
            user: null,
            message:
              "Open this dashboard from inside Telegram using the Admin menu button in the manager chat.",
          });
        }
        return;
      }
      try {
        const data = await api.me();
        if (!cancelled) {
          setBoot({ status: "ready", user: data.user, message: "" });
        }
      } catch (err) {
        if (cancelled) return;
        let message = err.message || "Could not open the dashboard.";
        if (err instanceof ApiError && err.status === 403) {
          message = "This dashboard is for the shop manager only.";
        }
        setBoot({ status: "error", user: null, message });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => () => clearTimeout(timerRef.current), []);

  const notify = useCallback((text, kind = "ok") => {
    setToast({ text, kind, id: Date.now() });
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(
      () => setToast(null),
      kind === "error" ? 5000 : 3500,
    );
  }, []);

  if (boot.status === "loading") {
    return (
      <div className="boot">
        <div className="boot-card" role="status">
          <div className="spinner" aria-hidden="true" />
          <h1>Admin Dashboard</h1>
          <p>Verifying your Telegram session…</p>
        </div>
      </div>
    );
  }

  if (boot.status === "error") {
    return (
      <div className="boot">
        <div className="boot-card" role="alert">
          <div className="boot-icon" aria-hidden="true">
            🔒
          </div>
          <h1>Admin Dashboard</h1>
          <p>{boot.message}</p>
        </div>
      </div>
    );
  }

  const user = boot.user || {};
  const displayName =
    [user.first_name, user.last_name].filter(Boolean).join(" ") ||
    user.username ||
    "Manager";

  return (
    <div className="app">
      <header className="app-header">
        <div className="header-top">
          <div>
            <p className="eyebrow">Sport Store</p>
            <h1>Admin Dashboard</h1>
          </div>
          <div className="manager-chip" title={user.username ? `@${user.username}` : ""}>
            <span className="avatar" aria-hidden="true">
              {displayName.slice(0, 1).toUpperCase()}
            </span>
            <span className="manager-name">{displayName}</span>
          </div>
        </div>
      </header>

      <main className="content">
        {tab === "overview" && <OverviewTab notify={notify} onOpenTab={setTab} />}
        {tab === "orders" && <OrdersTab notify={notify} />}
        {tab === "products" && <ProductsTab notify={notify} />}
        {tab === "customers" && <CustomersTab />}
        {tab === "alerts" && <AlertsTab notify={notify} />}
      </main>

      <nav className="tabbar" aria-label="Dashboard sections">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`tab ${tab === item.id ? "active" : ""}`}
            aria-current={tab === item.id ? "page" : undefined}
            onClick={() => setTab(item.id)}
          >
            <span className="tab-icon" aria-hidden="true">
              {item.icon}
            </span>
            <span className="tab-label">{item.label}</span>
          </button>
        ))}
      </nav>

      {toast && (
        <div
          key={toast.id}
          className={`toast toast-${toast.kind}`}
          role="status"
          aria-live="polite"
        >
          <span className="toast-icon" aria-hidden="true">
            {toast.kind === "error" ? "⚠️" : toast.kind === "info" ? "ℹ️" : "✅"}
          </span>
          <span>{toast.text}</span>
        </div>
      )}
    </div>
  );
}
