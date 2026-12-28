import hashlib
import os
from datetime import datetime, timezone
from unittest.mock import patch

import httpx

import app.storage as storage

R2_ENV = {
    "R2_ACCOUNT_ID": "d80a56be38af69eba7b9cd707099d947",
    "R2_BUCKET": "sport-store",
    "R2_ACCESS_KEY_ID": "test-access-key",
    "R2_SECRET_ACCESS_KEY": "test-secret-key",
    "R2_PUBLIC_BASE_URL": "https://pub-3c100f76f2704a3c958a4a262671b595.r2.dev/",
}
PUBLIC_BASE = "https://pub-3c100f76f2704a3c958a4a262671b595.r2.dev"
R2_HOST = "d80a56be38af69eba7b9cd707099d947.r2.cloudflarestorage.com"


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


def _clear_r2_env():
    return patch.dict(os.environ, {key: "" for key in storage.CONFIG_KEYS})


def main():
    _run()
    print("\nAll storage tests passed")


def _run():
    # 1. SigV4 signing matches the AWS "GET Object" documentation example.
    now = datetime(2013, 5, 24, tzinfo=timezone.utc)
    empty_hash = hashlib.sha256(b"").hexdigest()
    headers = storage.sigv4_headers(
        method="GET",
        canonical_uri="/test.txt",
        host="examplebucket.s3.amazonaws.com",
        headers={"range": "bytes=0-9"},
        payload_hash=empty_hash,
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        now=now,
        region="us-east-1",
        service="s3",
    )
    assert headers["x-amz-date"] == "20130524T000000Z", headers
    assert headers["Authorization"] == (
        "AWS4-HMAC-SHA256 "
        "Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    ), headers["Authorization"]
    assert headers["range"] == "bytes=0-9"
    assert "host" not in headers
    print("ok: SigV4 headers match AWS reference vector")

    # 2. Config detection, magic bytes, key + URL helpers.
    with _clear_r2_env():
        assert storage.is_configured() is False
        missing = storage.missing_config()
        assert missing == list(storage.CONFIG_KEYS), missing
        try:
            storage.put_object("products/001/x.png", b"data", "image/png")
            raise AssertionError("unconfigured storage must raise")
        except storage.StorageNotConfigured as exc:
            assert "R2_ACCESS_KEY_ID" in str(exc) and "test-secret" not in str(exc)
        try:
            storage.public_url("products/001/x.png")
            raise AssertionError("unconfigured public_url must raise")
        except storage.StorageNotConfigured:
            pass

    with patch.dict(os.environ, R2_ENV):
        assert storage.is_configured() is True
        assert storage.missing_config() == []
        assert storage.public_url("products/001/abc.webp") == (
            f"{PUBLIC_BASE}/products/001/abc.webp"
        )
        assert storage.key_from_public_url(
            f"{PUBLIC_BASE}/products/001/abc.png?x=1"
        ) == "products/001/abc.png"
        assert storage.key_from_public_url("https://example.com/products/001/abc.png") is None
        assert storage.key_from_public_url("") is None
        assert storage.key_from_public_url(f"{PUBLIC_BASE}/") is None

    assert storage.sniff_image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert storage.sniff_image_type(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert storage.sniff_image_type(b"RIFF1234WEBPrest") == "image/webp"
    assert storage.sniff_image_type(b"RIFF1234WAVErest") is None
    assert storage.sniff_image_type(b"GIF89a") is None
    assert storage.sniff_image_type(b"") is None

    key_one = storage.build_key("001", "png")
    key_two = storage.build_key("001", "png")
    assert key_one.startswith("products/001/") and key_one.endswith(".png")
    assert key_two != key_one and len(key_one.split("/")[-1]) == 36
    print("ok: config detection, magic-byte sniffing and key/URL helpers")

    # 3. put_object signs and sends a PUT to the R2 S3 endpoint.
    with patch.dict(os.environ, R2_ENV):
        body = b"\x89PNG\r\n\x1a\n" + b"payload"
        sent = {}

        def fake_send(method, url, headers, data):
            sent.update(method=method, url=url, headers=headers, body=data)
            return FakeResponse(200)

        with patch.object(storage, "_send", fake_send):
            url = storage.put_object("products/001/abc.png", body, "image/png")
        assert url == f"{PUBLIC_BASE}/products/001/abc.png"
        assert sent["method"] == "PUT"
        assert sent["url"] == f"https://{R2_HOST}/sport-store/products/001/abc.png"
        assert sent["body"] == body
        h = sent["headers"]
        assert h["content-type"] == "image/png"
        assert h["cache-control"] == "public, max-age=31536000, immutable"
        assert h["x-amz-content-sha256"] == hashlib.sha256(body).hexdigest()
        auth = h["Authorization"]
        assert auth.startswith(
            "AWS4-HMAC-SHA256 Credential=test-access-key/"
        ) and "/auto/s3/aws4_request" in auth, auth
        assert "SignedHeaders=cache-control;content-type;host;" in auth, auth
        assert "x-amz-content-sha256;x-amz-date" in auth, auth
        assert "host" not in h and "test-secret-key" not in auth

        for bad_type in ("image/gif", "application/octet-stream", ""):
            try:
                storage.put_object("products/001/x.bin", body, bad_type)
                raise AssertionError(f"content type {bad_type!r} must be rejected")
            except ValueError:
                pass

        # 4. delete_object sends a signed DELETE without content headers.
        deleted = {}

        def fake_delete_send(method, url, headers, data):
            deleted.update(method=method, url=url, headers=headers, body=data)
            return FakeResponse(204)

        with patch.object(storage, "_send", fake_delete_send):
            assert storage.delete_object("products/001/abc.png") is True
        assert deleted["method"] == "DELETE"
        assert deleted["url"] == f"https://{R2_HOST}/sport-store/products/001/abc.png"
        assert deleted["body"] == b""
        dh = deleted["headers"]
        assert "content-type" not in dh and "cache-control" not in dh
        assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date," in dh["Authorization"]
        assert dh["x-amz-content-sha256"] == hashlib.sha256(b"").hexdigest()
        print("ok: put_object/delete_object sign and target the R2 S3 endpoint")

    # 5. R2/network errors become StorageError without leaking secrets.
    with patch.dict(os.environ, R2_ENV):
        def fake_http_403(method, url, headers=None, content=None, timeout=None):
            assert "test-secret-key" not in str(headers)
            return FakeResponse(
                403,
                "<Error><Code>AccessDenied</Code><Message>Denied</Message></Error>",
            )

        with patch.object(httpx, "request", fake_http_403):
            try:
                storage.put_object("products/001/x.png", b"data", "image/png")
                raise AssertionError("403 must raise StorageError")
            except storage.StorageError as exc:
                text = str(exc)
                assert "403" in text and "AccessDenied" in text, text
                assert "test-secret-key" not in text and "test-access-key" not in text

        def fake_http_down(*args, **kwargs):
            raise httpx.ConnectError("connection refused")

        with patch.object(httpx, "request", fake_http_down):
            try:
                storage.delete_object("products/001/x.png")
                raise AssertionError("network failure must raise StorageError")
            except storage.StorageError as exc:
                assert "Could not reach image storage" in str(exc)
        print("ok: R2 and network failures raise safe StorageError")

    # 6. Public URL config must be http(s).
    bad_env = dict(R2_ENV, R2_PUBLIC_BASE_URL="r2.dev/not-a-url")
    with patch.dict(os.environ, bad_env):
        try:
            storage.put_object("products/001/x.png", b"data", "image/png")
            raise AssertionError("invalid public base URL must raise")
        except storage.StorageNotConfigured as exc:
            assert "R2_PUBLIC_BASE_URL" in str(exc)
        print("ok: invalid R2_PUBLIC_BASE_URL is rejected")


if __name__ == "__main__":
    main()
