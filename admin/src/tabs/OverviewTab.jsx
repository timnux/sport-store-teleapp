import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { Icon } from "../icons";
import {
  Empty,
  ErrorBox,
  Loading,
  PaymentBadge,
  RefreshButton,
  StatusBadge,
  alertTypeInfo,
  formatDate,
  money,
} from "../ui";

function StatCard({ label, value, hint, tone = "", onClick }) {
  const className = `stat-card ${tone ? `stat-${tone}` : ""} ${onClick ? "clickable" : ""}`;
  if (onClick) {
    return (
      <button type="button" className={className} onClick={onClick}>
        <span className="stat-label">{label}</span>
        <strong className="stat-value">{value}</strong>
        {hint && <span className="stat-hint">{hint}</span>}
      </button>
    );
  }
  return (
    <div className={className}>
      <span className="stat-label">{label}</span>
      <strong className="stat-value">{value}</strong>
      {hint && <span className="stat-hint">{hint}</span>}
    </div>
  );
}

export default function OverviewTab({ onOpenTab }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await api.dashboard());
    } catch (err) {
      setError(err.message || "Could not load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading && !data) return <Loading label="Loading dashboard…" />;
  if (error && !data) return <ErrorBox message={error} onRetry={load} />;
  if (!data) return null;

  const stats = data.stats;

  return (
    <section className="tab-panel">
      <div className="panel-head">
        <h2>Overview</h2>
        <RefreshButton onClick={load} busy={loading} />
      </div>

      {error && (
        <div className="banner-error" role="alert">
          {error}
        </div>
      )}

      <div className="stats-grid">
        <StatCard
          label="Pending orders"
          value={stats.pending_orders}
          hint="Waiting for confirmation"
          tone={stats.pending_orders ? "warn" : ""}
          onClick={() => onOpenTab("orders")}
        />
        <StatCard
          label="Today's orders"
          value={stats.today_orders}
          hint={`Today: ${money(stats.today_revenue)}`}
          onClick={() => onOpenTab("orders")}
        />
        <StatCard
          label="Confirmed revenue"
          value={money(stats.revenue)}
          hint={`Paid: ${money(stats.paid_revenue)}`}
          tone="ok"
        />
        <StatCard
          label="Unpaid confirmed"
          value={stats.unpaid_confirmed_orders}
          hint="Awaiting payment"
          tone={stats.unpaid_confirmed_orders ? "warn" : ""}
          onClick={() => onOpenTab("orders")}
        />
        <StatCard
          label="Low stock"
          value={stats.low_stock_count}
          hint={`${stats.out_of_stock_count} out of stock`}
          tone={stats.out_of_stock_count ? "danger" : stats.low_stock_count ? "warn" : ""}
          onClick={() => onOpenTab("products")}
        />
        <StatCard
          label="Open alerts"
          value={stats.open_alerts}
          hint="Handoffs & stock requests"
          tone={stats.open_alerts ? "danger" : ""}
          onClick={() => onOpenTab("alerts")}
        />
        <StatCard
          label="Customers"
          value={stats.customers_total}
          hint="Total registered"
          onClick={() => onOpenTab("customers")}
        />
        <StatCard
          label="Products"
          value={stats.products_total}
          hint="In catalog"
          onClick={() => onOpenTab("products")}
        />
      </div>

      <div className="card">
        <div className="card-head">
          <h3>Recent orders</h3>
          <button type="button" className="link-btn" onClick={() => onOpenTab("orders")}>
            View all
            <Icon name="arrow-right" size={14} />
          </button>
        </div>
        {data.recent_orders.length === 0 ? (
          <Empty
            icon="receipt-item"
            title="No orders yet"
            hint="New Telegram and web orders will appear here."
          />
        ) : (
          <ul className="row-list">
            {data.recent_orders.map((order) => (
              <li key={order.order_id}>
                <button type="button" className="row-btn" onClick={() => onOpenTab("orders")}>
                  <div className="row-main">
                    <div className="row-title">
                      #{order.order_id} ·{" "}
                      {order.customer.name || `Customer ${order.customer_id}`}
                    </div>
                    <div className="row-sub">
                      {formatDate(order.created_at)} · {order.channel} ·{" "}
                      {order.items.reduce((sum, item) => sum + Number(item.qty || 0), 0)}{" "}
                      item(s)
                    </div>
                  </div>
                  <div className="row-side">
                    <strong>{money(order.total)}</strong>
                    <div className="badge-row">
                      <StatusBadge status={order.status} />
                      <PaymentBadge status={order.payment_status} />
                    </div>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <div className="card-head">
          <h3>Low stock</h3>
          <span className="muted small">available ≤ {data.low_stock_threshold}</span>
        </div>
        {data.low_stock.length === 0 ? (
          <Empty
            icon="box-tick"
            title="Stock looks healthy"
            hint="No products at or below the low-stock threshold."
          />
        ) : (
          <ul className="row-list">
            {data.low_stock.map((product) => (
              <li key={product.product_id}>
                <button
                  type="button"
                  className="row-btn"
                  onClick={() => onOpenTab("products")}
                >
                  <div className="row-main">
                    <div className="row-title">
                      {product.product_id} · {product.name}
                    </div>
                    <div className="row-sub">
                      Stock {product.stock} · Reserved {product.reserved} · Price{" "}
                      {money(product.price)}
                    </div>
                  </div>
                  <div className="row-side">
                    <span
                      className={`stock-pill ${product.out_of_stock ? "danger" : "warn"}`}
                    >
                      {product.out_of_stock ? "Out" : `${product.available} left`}
                    </span>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <div className="card-head">
          <h3>Open alerts</h3>
          <button type="button" className="link-btn" onClick={() => onOpenTab("alerts")}>
            View all
            <Icon name="arrow-right" size={14} />
          </button>
        </div>
        {data.recent_alerts.length === 0 ? (
          <Empty
            icon="notification-bing"
            title="No open alerts"
            hint="Human handoffs and out-of-stock requests will show up here."
          />
        ) : (
          <ul className="row-list">
            {data.recent_alerts.map((alert) => {
              const typeInfo = alertTypeInfo(alert.type);
              return (
                <li key={alert.alert_id}>
                  <button type="button" className="row-btn" onClick={() => onOpenTab("alerts")}>
                    <div className="row-main">
                      <div className="row-title alert-type">
                        <Icon name={typeInfo.icon} size={15} />
                        {typeInfo.label}
                      </div>
                      <div className="row-sub">
                        {alert.reason}
                        {alert.message ? ` — “${alert.message.slice(0, 80)}${alert.message.length > 80 ? "…" : ""}”` : ""}
                      </div>
                    </div>
                    <div className="row-side">
                      <span className="muted small">{formatDate(alert.created_at)}</span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
