"""Run the offline test suite with deterministic dummy environment values.

Every test listed here must run without live Google Sheets, Telegram or Gemini
access. The dummy values are set only when a variable is absent so local runs
never pick up real credentials from ``.env``.

Usage:
  python scripts/run_tests.py
  python scripts/run_tests.py tests.test_shop_api
"""
import os
import subprocess
import sys

TESTS = [
    "tests.test_agent_resilience",
    "tests.test_catalog_api",
    "tests.test_commands",
    "tests.test_customer_form",
    "tests.test_manager_flow",
    "tests.test_product_images",
    "tests.test_products",
    "tests.test_rate_limits",
    "tests.test_shop_api",
    "tests.test_shop_ui",
    "tests.test_state_persistence",
    "tests.test_step7",
    "tests.test_tools",
    "tests.test_voice",
    "tests.test_web_orders",
]

DUMMY_ENV = {
    "GEMINI_API_KEY": "ci-dummy-gemini-key",
    "TELEGRAM_BOT_TOKEN": "123456:ci-dummy-token",
    "TELEGRAM_WEBHOOK_SECRET": "ci-dummy-webhook-secret",
    "MANAGER_CHAT_ID": "999",
    "GOOGLE_SHEET_ID": "ci-dummy-sheet",
    "LOG_LEVEL": "WARNING",
}


def build_env():
    env = os.environ.copy()
    for key, value in DUMMY_ENV.items():
        env.setdefault(key, value)
        if not env[key]:
            env[key] = value
    return env


def main(argv=None):
    modules = list(argv if argv is not None else sys.argv[1:]) or TESTS
    env = build_env()
    failed = []
    for module in modules:
        print(f"\n=== {module} ===", flush=True)
        result = subprocess.run([sys.executable, "-m", module], env=env)
        if result.returncode != 0:
            failed.append(module)
    print("\n=== summary ===")
    print(f"passed: {len(modules) - len(failed)}/{len(modules)}")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
