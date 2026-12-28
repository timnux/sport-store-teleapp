import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { Icon } from "../icons";
import {
  Badge,
  Empty,
  Loading,
  RefreshButton,
  money,
} from "../ui";

function toForm(product) {
  return {
    name: product.name || "",
    category: product.category || "",
    price: product.price === null || product.price === undefined ? "" : String(product.price),
    stock: product.stock === null || product.stock === undefined ? "" : String(product.stock),
    image_url: product.image_url || "",
    description: product.description || "",
  };
}

export default function ProductsTab({ notify }) {
  const [products, setProducts] = useState([]);
  const [threshold, setThreshold] = useState(3);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.products();
      setProducts(data.products || []);
      setThreshold(data.low_stock_threshold ?? 3);
    } catch (err) {
      setError(err.message || "Could not load products.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function startEdit(product) {
    setEditingId(product.product_id);
    setForm(toForm(product));
    setSaveError("");
  }

  function cancelEdit() {
    setEditingId(null);
    setForm(null);
    setSaveError("");
  }

  function setField(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function save(event, product) {
    event.preventDefault();
    if (!form || saving) return;
    const name = form.name.trim();
    if (!name) {
      setSaveError("Name is required.");
      return;
    }
    const priceText = String(form.price).trim();
    const price = Number(priceText);
    if (priceText === "" || !Number.isFinite(price) || price < 0) {
      setSaveError("Enter a valid price (0 or more).");
      return;
    }
    const stockText = String(form.stock).trim();
    const stock = Number(stockText);
    if (stockText === "" || !Number.isInteger(stock) || stock < 0) {
      setSaveError("Stock must be a whole number (0 or more).");
      return;
    }
    if (stock < Number(product.reserved || 0)) {
      setSaveError(`Stock cannot be below reserved quantity (${product.reserved}).`);
      return;
    }
    const imageUrl = form.image_url.trim();
    if (imageUrl && !/^https?:\/\/\S+$/i.test(imageUrl)) {
      setSaveError("Image URL must start with http:// or https://");
      return;
    }

    setSaving(true);
    setSaveError("");
    try {
      await api.updateProduct(product.product_id, {
        name,
        category: form.category.trim(),
        price,
        stock,
        image_url: imageUrl,
        description: form.description.trim(),
      });
      notify(`Product ${product.product_id} updated.`);
      cancelEdit();
      await load();
    } catch (err) {
      setSaveError(err.message || "Could not update product.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="tab-panel">
      <div className="panel-head">
        <h2>Products</h2>
        <RefreshButton onClick={load} busy={loading} />
      </div>
      <p className="panel-note">
        Low stock = available ≤ {threshold}. Stock cannot be set below the reserved
        quantity.
      </p>

      {error && (
        <div className="banner-error" role="alert">
          {error}
        </div>
      )}

      {loading && products.length === 0 && !error ? (
        <Loading label="Loading products…" />
      ) : !loading && products.length === 0 && !error ? (
        <Empty
          icon="box"
          title="No products found"
          hint="Add products to the Products sheet to see them here."
        />
      ) : (
        products.map((product) => {
          const editing = editingId === product.product_id;
          return (
            <article key={product.product_id} className="card product-card">
              <div className="product-top">
                <div className="product-thumb">
                  <span className="thumb-fallback" aria-hidden="true">
                    <Icon name="box" size={26} />
                  </span>
                  {product.image_url ? (
                    <img
                      src={product.image_url}
                      alt={product.name}
                      loading="lazy"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  ) : null}
                </div>
                <div className="product-info">
                  <div className="product-title-row">
                    <h3>{product.name}</h3>
                    <span className="muted small">#{product.product_id}</span>
                  </div>
                  <div className="badge-row">
                    <Badge tone="neutral">{product.category || "uncategorized"}</Badge>
                    {product.out_of_stock ? (
                      <Badge tone="danger">Out of stock</Badge>
                    ) : product.low_stock ? (
                      <Badge tone="warn">Low stock</Badge>
                    ) : (
                      <Badge tone="ok">In stock</Badge>
                    )}
                  </div>
                  <div className="product-price">{money(product.price)}</div>
                  <div className="stock-line">
                    Available <strong>{product.available}</strong> · Stock {product.stock} ·
                    Reserved {product.reserved}
                  </div>
                </div>
                {!editing && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => startEdit(product)}
                  >
                    <Icon name="edit-2" size={15} />
                    Edit
                  </button>
                )}
              </div>

              {!editing && product.description && (
                <p className="product-desc">{product.description}</p>
              )}

              {editing && form && (
                <form className="edit-form" onSubmit={(event) => save(event, product)}>
                  <label className="field">
                    <span>Name</span>
                    <input
                      value={form.name}
                      maxLength={120}
                      required
                      onChange={(event) => setField("name", event.target.value)}
                    />
                  </label>
                  <div className="field-row">
                    <label className="field">
                      <span>Category</span>
                      <input
                        value={form.category}
                        maxLength={60}
                        onChange={(event) => setField("category", event.target.value)}
                      />
                    </label>
                    <label className="field">
                      <span>Price (USD)</span>
                      <input
                        type="number"
                        inputMode="decimal"
                        min="0"
                        step="0.01"
                        value={form.price}
                        onChange={(event) => setField("price", event.target.value)}
                      />
                    </label>
                  </div>
                  <div className="field-row">
                    <label className="field">
                      <span>Stock (min {product.reserved} reserved)</span>
                      <input
                        type="number"
                        inputMode="numeric"
                        min={product.reserved}
                        step="1"
                        value={form.stock}
                        onChange={(event) => setField("stock", event.target.value)}
                      />
                    </label>
                    <label className="field">
                      <span>Reserved (locked)</span>
                      <input value={product.reserved} disabled readOnly />
                    </label>
                  </div>
                  <label className="field">
                    <span>Image URL</span>
                    <input
                      type="url"
                      inputMode="url"
                      placeholder="https://…"
                      maxLength={600}
                      value={form.image_url}
                      onChange={(event) => setField("image_url", event.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>Description</span>
                    <textarea
                      rows={3}
                      maxLength={2000}
                      value={form.description}
                      onChange={(event) => setField("description", event.target.value)}
                    />
                  </label>
                  {saveError && (
                    <p className="form-error" role="alert">
                      {saveError}
                    </p>
                  )}
                  <div className="action-row">
                    <button type="submit" className="btn btn-primary" disabled={saving}>
                      {saving ? (
                        "Saving…"
                      ) : (
                        <>
                          <Icon name="tick-circle" size={16} />
                          Save changes
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={saving}
                      onClick={cancelEdit}
                    >
                      <Icon name="close-circle" size={16} />
                      Cancel
                    </button>
                  </div>
                </form>
              )}
            </article>
          );
        })
      )}
    </section>
  );
}
