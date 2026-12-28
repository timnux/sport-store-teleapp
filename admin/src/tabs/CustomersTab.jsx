import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { Icon } from "../icons";
import { Empty, Loading, RefreshButton, SearchInput, formatDate, money } from "../ui";

export default function CustomersTab() {
  const [query, setQuery] = useState("");
  const [customers, setCustomers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.customers(query.trim());
      setCustomers(data.customers || []);
    } catch (err) {
      setError(err.message || "Could not load customers.");
    } finally {
      setLoading(false);
    }
  }, [query]);

  useEffect(() => {
    const timer = setTimeout(load, 200);
    return () => clearTimeout(timer);
  }, [load]);

  return (
    <section className="tab-panel">
      <div className="panel-head">
        <h2>Customers</h2>
        <RefreshButton onClick={load} busy={loading} />
      </div>

      <SearchInput
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search name, phone, address or ID…"
        label="Search customers"
      />

      {error && (
        <div className="banner-error" role="alert">
          {error}
        </div>
      )}

      {loading && customers.length === 0 && !error ? (
        <Loading label="Loading customers…" />
      ) : !loading && customers.length === 0 && !error ? (
        <Empty
          icon="profile-2user"
          title={query.trim() ? "No matching customers" : "No customers yet"}
          hint={
            query.trim()
              ? "Try a different search term."
              : "Customers are created automatically when they order."
          }
        />
      ) : (
        customers.map((customer) => (
          <article key={customer.customer_id} className="card customer-card">
            <div className="customer-card-head">
              <div className="avatar large" aria-hidden="true">
                {(customer.name || "?").slice(0, 1).toUpperCase()}
              </div>
              <div className="customer-card-main">
                <div className="row-title">
                  {customer.name || "Unnamed customer"}{" "}
                  <span className="muted small">#{customer.customer_id}</span>
                </div>
                <div className="muted small">
                  via {customer.channel || "unknown"} · joined {formatDate(customer.created_at)}
                </div>
              </div>
            </div>

            {(customer.phone || customer.address) && (
              <div className="customer-details">
                {customer.phone && (
                  <a className="customer-link" href={`tel:${customer.phone}`}>
                    <Icon name="call" size={15} />
                    <span>{customer.phone}</span>
                  </a>
                )}
                {customer.address && (
                  <div className="customer-address">
                    <Icon name="location" size={15} />
                    <span>{customer.address}</span>
                  </div>
                )}
              </div>
            )}

            <div className="customer-stats">
              <div>
                <span className="muted small">Orders</span>
                <strong>{customer.orders_count}</strong>
              </div>
              <div>
                <span className="muted small">Confirmed</span>
                <strong>{customer.confirmed_orders}</strong>
              </div>
              <div>
                <span className="muted small">Total spent</span>
                <strong>{money(customer.total_spent)}</strong>
              </div>
              <div>
                <span className="muted small">Last order</span>
                <strong className="small-strong">
                  {customer.last_order_at ? formatDate(customer.last_order_at) : "—"}
                </strong>
              </div>
            </div>
          </article>
        ))
      )}
    </section>
  );
}
