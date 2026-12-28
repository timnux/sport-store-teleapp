"""Cloudflare R2 object storage for product images (S3-compatible API).

Objects are uploaded with an AWS Signature Version 4 signed ``PUT`` to
``https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com/<R2_BUCKET>/<key>``. Signing
uses only the Python standard library + httpx (no boto3 dependency).

Environment variables (all required for uploads):
  R2_ACCOUNT_ID         Cloudflare account id
  R2_BUCKET             bucket name (for example ``sport-store``)
  R2_ACCESS_KEY_ID      R2 API token access key id
  R2_SECRET_ACCESS_KEY  R2 API token secret access key
  R2_PUBLIC_BASE_URL    public bucket base URL (r2.dev subdomain or custom domain)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote, unquote, urlparse
from uuid import uuid4

import httpx

CONFIG_KEYS = (
    "R2_ACCOUNT_ID",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_PUBLIC_BASE_URL",
)

IMAGE_CONTENT_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
CACHE_CONTROL = "public, max-age=31536000, immutable"
R2_REGION = "auto"
R2_SERVICE = "s3"


class StorageNotConfigured(RuntimeError):
    """Raised when one or more R2_* environment variables are missing/invalid."""


class StorageError(RuntimeError):
    """Raised when the R2 API rejects a request or cannot be reached."""


def missing_config():
    return [name for name in CONFIG_KEYS if not str(os.environ.get(name, "")).strip()]


def is_configured():
    return not missing_config()


def _config():
    missing = missing_config()
    if missing:
        raise StorageNotConfigured(
            "Image storage is not configured (missing: " + ", ".join(missing) + ")"
        )
    public_base = os.environ["R2_PUBLIC_BASE_URL"].strip().rstrip("/")
    parsed = urlparse(public_base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise StorageNotConfigured("R2_PUBLIC_BASE_URL must be an http(s) URL")
    return {
        "account_id": os.environ["R2_ACCOUNT_ID"].strip(),
        "bucket": os.environ["R2_BUCKET"].strip(),
        "access_key_id": os.environ["R2_ACCESS_KEY_ID"].strip(),
        "secret_access_key": os.environ["R2_SECRET_ACCESS_KEY"].strip(),
        "public_base_url": public_base,
    }


def sniff_image_type(data):
    """Detect JPEG/PNG/WebP from magic bytes; return None for anything else."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def build_key(product_id, extension):
    ext = str(extension).lower().lstrip(".")
    return f"products/{str(product_id).strip()}/{uuid4().hex}.{ext}"


def _public_url(cfg, key):
    return f"{cfg['public_base_url']}/{quote(key.lstrip('/'), safe='/')}"


def public_url(key):
    return _public_url(_config(), key)


def key_from_public_url(url):
    """Return the object key if ``url`` points inside R2_PUBLIC_BASE_URL."""
    raw = str(url or "").strip()
    base = str(os.environ.get("R2_PUBLIC_BASE_URL", "")).strip().rstrip("/")
    if not raw or not base or not raw.startswith(base + "/"):
        return None
    remainder = raw[len(base) + 1:].split("?", 1)[0].split("#", 1)[0]
    if not remainder:
        return None
    return unquote(remainder)


def _hmac_sha256(key, msg):
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret, date_stamp, region=R2_REGION, service=R2_SERVICE):
    k_date = _hmac_sha256(("AWS4" + secret).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _canonical_uri(bucket, key):
    segments = [quote(bucket, safe="-_.~")]
    segments += [quote(part, safe="-_.~") for part in str(key).lstrip("/").split("/")]
    return "/" + "/".join(segments)


def sigv4_headers(
    *,
    method,
    canonical_uri,
    host,
    headers,
    payload_hash,
    access_key,
    secret_key,
    now,
    region=R2_REGION,
    service=R2_SERVICE,
):
    """Return headers (including Authorization) for a SigV4-signed request.

    ``headers`` holds extra headers to sign (for example content-type). The
    host, x-amz-content-sha256 and x-amz-date headers are added automatically.
    """
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    all_headers = {
        str(name).lower(): " ".join(str(value).strip().split())
        for name, value in (headers or {}).items()
    }
    all_headers["host"] = host
    all_headers["x-amz-content-sha256"] = payload_hash
    all_headers["x-amz-date"] = amz_date
    signed_names = sorted(all_headers)
    canonical_headers = "".join(
        f"{name}:{all_headers[name]}\n" for name in signed_names
    )
    signed_headers = ";".join(signed_names)
    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        "",
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    signature = hmac.new(
        _signing_key(secret_key, date_stamp, region, service),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    out = {
        name: value
        for name, value in all_headers.items()
        if name not in ("host", "x-amz-content-sha256", "x-amz-date")
    }
    out["x-amz-content-sha256"] = payload_hash
    out["x-amz-date"] = amz_date
    out["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return out


def _send(method, url, headers, body):
    try:
        response = httpx.request(
            method, url, headers=headers, content=body, timeout=30.0
        )
    except httpx.HTTPError as exc:
        raise StorageError("Could not reach image storage.") from exc
    if response.status_code >= 300:
        code = ""
        match = re.search(r"<Code>([^<]+)</Code>", response.text or "")
        if match:
            code = match.group(1)
        detail = str(response.status_code) + (f" {code}" if code else "")
        raise StorageError(f"Image storage request failed ({detail}).")
    return response


def _signed_request(cfg, method, key, body, extra_headers=None):
    host = f"{cfg['account_id']}.r2.cloudflarestorage.com"
    canonical_uri = _canonical_uri(cfg["bucket"], key)
    headers = sigv4_headers(
        method=method,
        canonical_uri=canonical_uri,
        host=host,
        headers=extra_headers or {},
        payload_hash=hashlib.sha256(body).hexdigest(),
        access_key=cfg["access_key_id"],
        secret_key=cfg["secret_access_key"],
        now=datetime.now(timezone.utc),
    )
    return f"https://{host}{canonical_uri}", headers


def put_object(key, data, content_type):
    """Upload ``data`` to R2 under ``key`` and return its public URL."""
    if content_type not in IMAGE_CONTENT_TYPES:
        raise ValueError("Unsupported image content type")
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    cfg = _config()
    body = bytes(data)
    url, headers = _signed_request(
        cfg,
        "PUT",
        key,
        body,
        {"content-type": content_type, "cache-control": CACHE_CONTROL},
    )
    _send("PUT", url, headers, body)
    return _public_url(cfg, key)


def delete_object(key):
    """Delete an object from R2 (used best-effort when replacing an image)."""
    cfg = _config()
    url, headers = _signed_request(cfg, "DELETE", key, b"")
    _send("DELETE", url, headers, b"")
    return True
