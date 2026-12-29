"""Offline checks for the English-only Shop Mini App UI.

Runs the dependency-free Node tests (pure helpers + fake-DOM app flows) when
``node`` is available and performs static checks on the shipped web assets.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
JS_TESTS = [
    ROOT / "tests" / "js" / "shop_core.test.js",
    ROOT / "tests" / "js" / "shop_app.test.js",
]
KHMER_RE = re.compile(r"[\u1780-\u17ff]")


def _read(name):
    path = WEB_DIR / name
    assert path.is_file(), f"missing web asset: {name}"
    return path.read_text(encoding="utf-8")


def _check_assets():
    index_html = _read("index.html")
    app_js = _read("app.js")
    core_js = _read("shop_core.js")
    styles_css = _read("styles.css")
    assets = {
        "index.html": index_html,
        "app.js": app_js,
        "shop_core.js": core_js,
        "styles.css": styles_css,
    }

    # English-only UI: no Khmer script characters in any shipped asset.
    for name, content in assets.items():
        assert not KHMER_RE.search(content), f"{name} contains Khmer UI text"

    # No language toggle / i18n hooks in the Mini App.
    for token in ("lang-switch", "lang-button", "data-i18n", "shop_lang"):
        assert token not in index_html, f"index.html contains {token}"
        assert token not in app_js, f"app.js contains {token}"
    assert '<html lang="en">' in index_html
    assert "Sport Store" in index_html

    # Scripts load in dependency order: icons -> core helpers -> app.
    icons_at = index_html.find('src="icons.js"')
    core_at = index_html.find('src="shop_core.js"')
    app_at = index_html.find('src="app.js"')
    assert 0 < icons_at < core_at < app_at, "unexpected script order"

    # Accessibility and UX hooks in the markup.
    for token in (
        'id="search-clear"',
        'role="dialog"',
        'aria-modal="true"',
        'aria-labelledby="cart-title"',
        'aria-haspopup="dialog"',
        'id="order-result"',
        'role="status"',
        'aria-live="polite"',
        'id="auth-banner"',
        'id="orders-list"',
    ):
        assert token in index_html, f"index.html missing {token}"

    # App wiring and lowercase English-only helper usage.
    for token in (
        "window.ShopCore",
        "filterProducts",
        "categoriesOf",
        "isValidPhone",
        "checkoutErrorMessage",
        "clearFilters",
        "skeleton-card",
        "skeleton-order",
        "catalog-state",
        "shop_cart",
        "/api/shop/session",
        "/api/shop/orders",
        "/api/orders",
        "/api/products",
        "X-Telegram-Init-Data",
    ):
        assert token in app_js, f"app.js missing {token}"

    # Core module is UMD (browser global + Node require for offline tests).
    assert "root.ShopCore" in core_js and "module.exports" in core_js

    # Mobile / accessibility polish.
    for token in (
        ".search-clear",
        ".card-placeholder-text",
        ".skeleton-card",
        ".skeleton-order",
        ".skeleton-media",
        ".skeleton-line",
        "@keyframes skeleton-shimmer",
        "body.cart-open",
        "min-height: 44px",
        "@media (prefers-reduced-motion: reduce)",
    ):
        assert token in styles_css, f"styles.css missing {token}"

    print("ok: web assets are English-only with session 3 UX hooks")


def _run_node_tests(node):
    for test_path in JS_TESTS:
        assert test_path.is_file(), f"missing JS test: {test_path}"
        result = subprocess.run(
            [node, str(test_path)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr, file=sys.stderr)
            raise AssertionError(f"JS test failed: {test_path.name}")
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        summary = lines[-1] if lines else "passed"
        print(f"ok: {test_path.name}: {summary}")


def main():
    _check_assets()
    node = shutil.which("node")
    if node:
        _run_node_tests(node)
    else:
        print("skip: node not found; JS tests were not run")
    print("\nAll shop UI tests passed")


if __name__ == "__main__":
    main()
