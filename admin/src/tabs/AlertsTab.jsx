import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { Icon } from "../icons";
import {
  AlertTypeBadge,
  Badge,
  Empty,
  Loading,
  RefreshButton,
  formatDate,
} from "../ui";

const FILTERS = [
  { id: "open", label: "Open" },
  { id: "all", label: "All" },
  { id: "resolved", label: "Resolved" },
];

export default function AlertsTab({ notify }) {
  const [filter, setFilter] = useState("open");
  const [data, setData] = useState({ alerts: [], open_count: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await api.alerts(filter));
    } catch (err) {
      setError(err.message || "Could not load alerts.");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    load();
  }, [load]);

  async function resolve(alert) {
    setBusyId(alert.alert_id);
    try {
      const result = await api.resolveAlert(alert.alert_id);
      notify(
        result.already
          ? `Alert #${alert.alert_id} was already resolved.`
          : `Alert #${alert.alert_id} resolved.`,
        result.already ? "info" : "ok",
      );
      await load();
    } catch (err) {
      notify(err.message || "Could not resolve alert.", "error");
    } finally {
      setBusyId(null);
    }
  }

  const alerts = data.alerts || [];

  return (
    <section className="tab-panel">
      <div className="panel-head">
        <h2>Alerts</h2>
        <RefreshButton onClick={load} busy={loading} />
      </div>

      <div className="chips" role="group" aria-label="Filter alerts">
        {FILTERS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`chip ${filter === item.id ? "active" : ""}`}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
            {item.id === "open" && (
              <span className="chip-count">{data.open_count ?? 0}</span>
            )}
          </button>
        ))}
      </div>

      {error && (
        <div className="banner-error" role="alert">
          {error}
        </div>
      )}

      {loading && alerts.length === 0 && !error ? (
        <Loading label="Loading alerts…" />
      ) : !loading && alerts.length === 0 && !error ? (
        <Empty
          icon="notification-bing"
          title={filter === "open" ? "No open alerts" : "No alerts found"}
          hint="Human handoffs and out-of-stock requests will show up here."
        />
      ) : (
        alerts.map((alert) => {
          const open = alert.status === "open";
          return (
            <article
              key={alert.alert_id}
              className={`card alert-card ${open ? "" : "resolved"}`}
            >
              <div className="alert-head">
                <div className="badge-row">
                  <AlertTypeBadge type={alert.type} />
                  <Badge tone={open ? "danger" : "ok"}>
                    {open ? "Open" : "Resolved"}
                  </Badge>
                </div>
                <span className="muted small">#{alert.alert_id}</span>
              </div>
              <div className="alert-meta">
                {formatDate(alert.created_at)} · {alert.channel || "unknown"}:
                {alert.chat_id || "—"}
              </div>
              {alert.reason && <div className="alert-reason">{alert.reason}</div>}
              {alert.message && (
                <blockquote className="alert-message">{alert.message}</blockquote>
              )}
              {open && (
                <div className="action-row">
                  <button
                    type="button"
                    className="btn btn-primary btn-small"
                    disabled={busyId === alert.alert_id}
                    onClick={() => resolve(alert)}
                  >
                    {busyId === alert.alert_id ? (
                      "Resolving…"
                    ) : (
                      <>
                        <Icon name="tick-circle" size={15} />
                        Mark resolved
                      </>
                    )}
                  </button>
                </div>
              )}
            </article>
          );
        })
      )}
    </section>
  );
}
