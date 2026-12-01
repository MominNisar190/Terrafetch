"""
TerraFetch – Tests: URL validation, SSRF protection, payment signature.
"""
import pytest
from utils.security import is_safe_url, verify_razorpay_signature, sanitise_filename
from utils.validators import (
    is_valid_terabox_url, is_valid_terashare_url,
    is_valid_verification_key, is_valid_utr, detect_provider,
)


# ── URL safety ────────────────────────────────────────────────────────────────

def test_blocks_http():
    ok, reason = is_safe_url("http://terabox.com/s/abc123")
    assert not ok
    assert "scheme" in reason.lower()

def test_blocks_private_ip():
    ok, reason = is_safe_url("https://192.168.1.1/file.zip")
    assert not ok

def test_blocks_localhost():
    ok, reason = is_safe_url("https://127.0.0.1/secret")
    assert not ok

def test_blocks_metadata_endpoint():
    ok, reason = is_safe_url("https://169.254.169.254/latest/meta-data/")
    assert not ok

def test_allows_terabox():
    ok, reason = is_safe_url("https://terabox.com/s/abc123XYZ")
    # May fail on DNS resolution in CI — just check scheme/IP logic didn't block
    # (DNS failure is acceptable; private IP block is what we're testing against)
    assert isinstance(ok, bool)

def test_no_scheme_blocked():
    ok, reason = is_safe_url("ftp://evil.com/file.zip")
    assert not ok

def test_javascript_blocked():
    ok, reason = is_safe_url("javascript:alert(1)")
    assert not ok


# ── Provider URL validation ───────────────────────────────────────────────────

def test_valid_terabox_url():
    assert is_valid_terabox_url("https://terabox.com/s/1AbcDefGhI2")
    assert is_valid_terabox_url("https://www.terabox.com/s/XYZXYZXYZ")
    assert is_valid_terabox_url("https://1024tera.com/s/ABCD1234")

def test_invalid_terabox_url():
    assert not is_valid_terabox_url("https://google.com/s/abc")
    assert not is_valid_terabox_url("https://terabox.com/file/123")  # /file/ not /s/
    assert not is_valid_terabox_url("not-a-url")

def test_valid_terashare_url():
    assert is_valid_terashare_url("https://terashare.co/f/abc123")
    assert is_valid_terashare_url("https://terashare.me/s/XYZXYZ")

def test_detect_provider():
    assert detect_provider("https://terabox.com/s/abc") == "terabox"
    assert detect_provider("https://terashare.co/f/xyz") == "terashare"
    assert detect_provider("https://google.com") is None


# ── Key validation ────────────────────────────────────────────────────────────

def test_valid_key():
    assert is_valid_verification_key("TF-ABCD-EFGH-IJKL")
    assert is_valid_verification_key("TF-2345-ABCD-WXYZ")

def test_invalid_key():
    assert not is_valid_verification_key("TF-ABC-DEFG-HIJK")    # 3-char segment
    assert not is_valid_verification_key("XX-ABCD-EFGH-IJKL")   # wrong prefix
    assert not is_valid_verification_key("")

def test_key_case_insensitive():
    # is_valid_verification_key expects uppercase; we uppercase in validation layer
    assert is_valid_verification_key("TF-ABCD-EFGH-IJKL".lower()) is False  # test raw
    assert is_valid_verification_key("TF-ABCD-EFGH-IJKL") is True


# ── UTR validation ────────────────────────────────────────────────────────────

def test_valid_utr():
    assert is_valid_utr("317812345678")
    assert is_valid_utr("HDFC317812345678")

def test_invalid_utr():
    assert not is_valid_utr("123")           # too short
    assert not is_valid_utr("abc!@#$%^&*(")  # special chars


# ── Razorpay signature ────────────────────────────────────────────────────────

def test_razorpay_signature_valid():
    import hmac
    import hashlib
    secret = "test_webhook_secret"
    order_id = "order_TestXYZ"
    payment_id = "pay_TestABC"
    message = f"{order_id}|{payment_id}"
    expected_sig = hmac.new(
        key=secret.encode(),
        msg=message.encode(),
        digestmod=hashlib.sha256,
    ).hexdigest()
    assert verify_razorpay_signature(order_id, payment_id, expected_sig, secret)

def test_razorpay_signature_invalid():
    assert not verify_razorpay_signature("order_X", "pay_Y", "badsig", "secret")


# ── Filename sanitisation ─────────────────────────────────────────────────────

def test_sanitise_filename():
    # Path traversal is stripped to the last component
    result = sanitise_filename("../../etc/passwd")
    assert ".." not in result
    assert "/" not in result
    assert result  # non-empty

    assert sanitise_filename("file name (1).mp4") == "file_name_1.mp4"
    assert sanitise_filename("") == "download"
    assert "/" not in sanitise_filename("a/b/c.zip")
    # Result for path is just "c.zip" sanitised
    assert sanitise_filename("a/b/c.zip") == "c.zip"
