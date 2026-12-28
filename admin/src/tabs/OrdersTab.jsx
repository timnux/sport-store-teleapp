import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { Icon } from "../icons";
import {
  Empty,
  Loading,
  PaymentBadge,
  RefreshButton,
  SearchInput,
  StatusBadge,
  formatDate,
  money,
} from "../ui";

const FILTERS = [
  { id: "all", label: "All" },
  { id: "pending", label: "Pending" },
  { id: "confirmed", label: "Confirmed" },
  { id: "unpaid", label: "Unpaid" },
  { id: "paid", label: "Paid" },
  { id: "rejected", label: "Rejected" },
];

export default function OrdersTab({ notify }) {
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [data, setData] = useState({ orders: [], counts: {} });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await api.orders({ status: filter, q: query.trim() }));
    } catch (err) {
      setError(err.message || "Could not load orders.");
    } finally {
      setLoading(false);
    }
  }, [filter, query]);

  useEffect(() => {
    const timer = setTimeout(load, 200);
    return () => clearTimeout(timer);
  }, [load]);

  async function runAction(order, action) {
    if (action === "reject") {
      const confirmed = window.confirm(
        `Reject order #${order.order_id}?\nReserved stock will be released and the customer will be notified.`,
      );
      if (!confirmed) return;
    }
    setBusy({ id: order.order_id, action });
    try {
      let result;
      if (action === "confirm") result = await api.confirmOrder(order.order_id);
      else if (action === "reject") result = await api.rejectOrder(order.order_id);
      else result = await api.markPaid(order.order_id);
      notify(
        result.message || `Order #${order.order_id} updated.`,
        result.already ? "info" : "ok",
      );
      await load();
    } catch (err) {
      notify(err.message || "Action failed.", "error");
    } finally {
      setBusy(null);
    }
  }

  const orders = data.orders || [];
  const counts = data.counts || {};
  const busyFor = (orderId) => (busy && busy.id === orderId ? busy.action : null);

  return (
    <section className="tab-panel">
      <div className="panel-head">
        <h2>Orders</h2>
        <RefreshButton onClick={load} busy={loading} />
      </div>

      <div className="chips" role="group" aria-label="Filter orders by status">
        {FILTERS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`chip ${filter === item.id ? "active" : ""}`}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
            <span className="chip-count">{counts[item.id] ?? 0}</span>
          </button>
        ))}
      </div>

      <SearchInput
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search order #, customer name or phone…"
        label="Search orders"
      />

      {error && (
        <div className="banner-error" role="alert">
          {error}
        </div>
      )}

      {loading && orders.length === 0 && !error ? (
        <Loading label="Loading orders…" />
      ) : !loading && orders.length === 0 && !error ? (
        <Empty
          icon="receipt-item"
          title={query.trim() || filter !== "all" ? "No matching orders" : "No orders yet"}
          hint={
            query.trim() || filter !== "all"
              ? "Try a different filter or search term."
              : "New Telegram and web orders will appear here."
          }
        />
      ) : (
        orders.map((order) => {
          const active = busyFor(order.order_id);
          const paid = order.payment_status === "paid";
          const showMarkPaid = order.status !== "rejected" && !paid;
          const showActions =
            order.status === "pending" || (order.status === "confirmed" && !paid);
          return (
            <article key={order.order_id} className="card order-card">
              <div className="order-head">
                <div>
                  <div className="order-id">
                    #{order.order_id}{" "}
                    <span className="muted small">· {order.channel}</span>
                  </div>
                  <div className="muted small">{formatDate(order.created_at)}</div>
                </div>
                <div className="badge-row">
                  <StatusBadge status={order.status} />
                  <PaymentBadge status={order.payment_status} />
                </div>
              </div>

              <div className="customer-block">
                <div className="customer-name">
                  {order.customer.name || `Customer ${order.customer_id}`}
                </div>
                {order.customer.phone && (
                  <a className="customer-link" href={`tel:${order.customer.phone}`}>
                    <Icon name="call" size={15} />
                    <span>{order.customer.phone}</span>
                  </a>
                )}
                {order.customer.address && (
                  <div className="customer-address">
                    <Icon name="location" size={15} />
                    <span>{order.customer.address}</span>
                  </div>
                )}
              </div>

              <ul className="items-list">
                {order.items.map((item, index) => (
                  <li key={`${order.order_id}-${index}`}>
                    <span className="item-name">
                      {item.name || `Product ${item.product_id}`}{" "}
                      <span className="muted">× {item.qty}</span>
                    </span>
                    <span className="item-price">
                      {money(
                        item.subtotal ??
                          Number(item.unit_price || 0) * Number(item.qty || 0),
                      )}
                    </span>
                  </li>
                ))}
              </ul>

              <div className="order-total">
                <span>Total</span>
                <strong>{money(order.total)}</strong>
              </div>

              {showActions && (
                <div className="action-row">
                  {order.status === "pending" && (
                    <>
                      <button
                        type="button"
                        className="btn btn-ok"
                        disabled={Boolean(active)}
                        onClick={() => runAction(order, "confirm")}
                      >
                        {active === "confirm" ? (
                          "Confirming…"
                        ) : (
                          <>
                            <Icon name="tick-circle" size={16} />
                            Confirm
                          </>
                        )}
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        disabled={Boolean(active)}
                        onClick={() => runAction(order, "reject")}
                      >
                        {active === "reject" ? (
                          "Rejecting…"
                        ) : (
                          <>
                            <Icon name="close-circle" size={16} />
                            Reject
                          </>
                        )}
                      </button>
                    </>
                  )}
                  {showMarkPaid && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={Boolean(active)}
                      onClick={() => runAction(order, "mark_paid")}
                    >
                      {active === "mark_paid" ? (
                        "Saving…"
                      ) : (
                        <>
                          <Icon name="money-tick" size={16} />
                          Mark paid
                        </>
                      )}
                    </button>
                  )}
                </div>
              )}
            </article>
          );
        })
      )}
    </section>
  );
}
