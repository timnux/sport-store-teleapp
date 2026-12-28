import { Icon } from "./icons";

export function money(value) {
  const amount = Number(value || 0);
  return `$${amount.toFixed(2)}`;
}

export function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const STATUS_LABELS = {
  pending: "Pending",
  confirmed: "Confirmed",
  rejected: "Rejected",
};

const STATUS_TONES = {
  pending: "warn",
  confirmed: "ok",
  rejected: "danger",
};

export function Badge({ tone = "neutral", children }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function StatusBadge({ status }) {
  const key = String(status || "pending").toLowerCase();
  return (
    <Badge tone={STATUS_TONES[key] || "neutral"}>
      {STATUS_LABELS[key] || key}
    </Badge>
  );
}

export function PaymentBadge({ status }) {
  const paid = String(status || "").toLowerCase() === "paid";
  return <Badge tone={paid ? "ok" : "warn"}>{paid ? "Paid" : "Unpaid"}</Badge>;
}

const ALERT_TYPES = {
  out_of_stock: { label: "Out of stock", icon: "box-remove", tone: "warn" },
  handoff: { label: "Human handoff", icon: "message-question", tone: "info" },
};

export function alertTypeInfo(type) {
  if (ALERT_TYPES[type]) return ALERT_TYPES[type];
  return { label: type || "alert", icon: "notification", tone: "neutral" };
}

export function AlertTypeBadge({ type }) {
  const info = alertTypeInfo(type);
  return (
    <Badge tone={info.tone}>
      <Icon name={info.icon} size={13} strokeWidth={1.9} />
      <span>{info.label}</span>
    </Badge>
  );
}

export function Loading({ label = "Loading…" }) {
  return (
    <div className="state-card" role="status">
      <div className="spinner" aria-hidden="true" />
      <p>{label}</p>
    </div>
  );
}

export function ErrorBox({ message, onRetry }) {
  return (
    <div className="state-card" role="alert">
      <span className="state-icon" aria-hidden="true">
        <Icon name="danger" size={30} />
      </span>
      <p className="state-title">Something went wrong</p>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="btn btn-ghost btn-small" onClick={onRetry}>
          <Icon name="refresh-2" size={14} />
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ icon = "box", title, hint }) {
  return (
    <div className="state-card state-empty">
      <span className="state-icon" aria-hidden="true">
        <Icon name={icon} size={30} />
      </span>
      <p className="state-title">{title}</p>
      {hint && <p>{hint}</p>}
    </div>
  );
}

export function SearchInput({ value, onChange, placeholder, label }) {
  return (
    <div className="search-wrap">
      <Icon name="search-normal" size={17} />
      <input
        className="input search-input"
        type="search"
        placeholder={placeholder}
        aria-label={label}
        value={value}
        onChange={onChange}
      />
    </div>
  );
}

export function RefreshButton({ onClick, busy }) {
  return (
    <button
      type="button"
      className="btn btn-ghost btn-small"
      onClick={onClick}
      disabled={busy}
    >
      <span className={`refresh-icon ${busy ? "spinning" : ""}`} aria-hidden="true">
        <Icon name="refresh-2" size={15} />
      </span>
      {busy ? "Loading…" : "Refresh"}
    </button>
  );
}
