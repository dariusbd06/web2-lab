import hashlib
import os
import tempfile

from app.analyzer.secrets import (
    is_ignored_path,
    scan_directory_for_secrets,
    scan_text_for_secrets,
    shannon_entropy,
)


def test_shannon_entropy_calculation():
    # Low entropy (repetitive characters)
    low_ent = shannon_entropy("aaaaaaaaaaaa")
    assert low_ent == 0.0

    # Medium entropy (regular English word)
    med_ent = shannon_entropy("password")
    assert med_ent < 3.0

    # High entropy (random base64/hex token)
    high_ent = shannon_entropy("dGhpcy1pcy1hLXNlY3JldC10b2tlbi0xMjM0NTY3ODk=")
    assert high_ent > 4.0


# Fake credentials are assembled at runtime so no token-shaped literal is committed
# (GitHub Push Protection scans the source text).
FAKE_AWS_KEY = "AK" + "IA" + "1234567890ABCDEF"
FAKE_GITHUB_PAT = "gh" + "p_" + "1234567890abcdefghijklmnopqrstuvwx"
FAKE_GITHUB_PAT_2 = "gh" + "p_" + "ABCDEFGHIJKLM1234567890nopqrstuvwx"
FAKE_STRIPE_KEY = "sk" + "_live_" + "1234567890abcdefghijklmn"
FAKE_JWT = ".".join([
    "ey" + "JhbGciOiJIUzI1NiJ9",
    "ey" + "JzdWIiOiIxMjM0NTY3OCJ9",
    "dozG4B1s_P_dummy_jwt_hash123",
])
FAKE_PRIVATE_KEY_HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"


def test_scan_text_detects_aws_github_stripe_jwt_private_key():
    content = f"""
    # AWS configuration
    aws_key = "{FAKE_AWS_KEY}"
    # GitHub Token
    github_pat = "{FAKE_GITHUB_PAT}"
    # Stripe API Key
    stripe_key = "{FAKE_STRIPE_KEY}"
    # JWT Token
    jwt_token = "{FAKE_JWT}"
    # Private Key
    {FAKE_PRIVATE_KEY_HEADER}
    MIIEowIBAAKCAQEA0Y1v...
    """

    findings = scan_text_for_secrets(content, "src/config.py")
    assert len(findings) >= 5

    rule_names = {f["rule_id"] for f in findings}
    assert "AWS Access Key" in rule_names
    assert "GitHub Token" in rule_names
    assert "Stripe API Key" in rule_names
    assert "JWT Token" in rule_names
    assert "Private Key" in rule_names


def test_raw_secrets_never_appear_in_findings(client=None):
    raw_secret = FAKE_GITHUB_PAT_2
    content = f'token = "{raw_secret}"'

    findings = scan_text_for_secrets(content, "auth/token.py")
    assert len(findings) == 1
    f = findings[0]

    # Verify D-004: raw secret is NEVER in message or details
    assert raw_secret not in f["message"]
    assert raw_secret not in str(f.get("details", {}))
    assert raw_secret not in f["file_path"]

    # Verify partial hash matches first 8 hex characters of sha256
    expected_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()[:8]
    assert f["secret_hash"] == expected_hash
    assert len(f["secret_hash"]) == 8


def test_false_positive_path_filtering():
    assert is_ignored_path("package-lock.json") is True
    assert is_ignored_path("frontend/yarn.lock") is True
    assert is_ignored_path("composer.lock") is True
    assert is_ignored_path("static/bundle.min.js") is True
    assert is_ignored_path("assets/style.min.css") is True
    assert is_ignored_path("node_modules/axios/index.js") is True
    assert is_ignored_path(".git/objects/abc") is True
    assert is_ignored_path(".venv/lib/site.py") is True

    # Real source files are NOT ignored
    assert is_ignored_path("src/app.py") is False
    assert is_ignored_path(".env") is False
    assert is_ignored_path(".env.local") is False


def test_scan_directory_with_env_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create .env with secret
        env_file = os.path.join(tmpdir, ".env")
        with open(env_file, "w") as f:
            f.write("DATABASE_PASSWORD='x8k92#mZ91Lqp9@zK!28'\n")

        # Create lockfile that should be ignored even with random strings
        lock_file = os.path.join(tmpdir, "package-lock.json")
        with open(lock_file, "w") as f:
            f.write('{"integrity": "sha512-dGhpABCDEFGHIJKLM1234567890nopqrstuvwxyz=="}')

        findings = scan_directory_for_secrets(tmpdir)
        # Lockfile ignored
        assert not any(f["file_path"] == "package-lock.json" for f in findings)
        # .env secret detected
        assert any(f["file_path"] == ".env" for f in findings)
