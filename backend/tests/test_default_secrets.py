"""Default secrets from .env.example are never accepted as real ones."""

from app.config import Settings


def test_default_secrets_are_replaced_outside_production():
    s = Settings(app_env="development", jwt_secret="replace-with-a-long-random-string",
                 admin_password="change-this-password", _env_file=None)
    assert s.jwt_secret != "replace-with-a-long-random-string" and len(s.jwt_secret) >= 32
    assert s.admin_password != "change-this-password" and len(s.admin_password) >= 12
    assert s.security_problems() == ["WHATSAPP_APP_SECRET is not set, so webhook signatures can't be verified"]


def test_strong_secrets_are_kept_and_generated_ones_differ_between_runs():
    kept = Settings(app_env="development", jwt_secret="x" * 40, admin_password="a-strong-password", _env_file=None)
    assert kept.jwt_secret == "x" * 40 and kept.admin_password == "a-strong-password"
    a = Settings(app_env="development", jwt_secret="change-me", _env_file=None)
    b = Settings(app_env="development", jwt_secret="change-me", _env_file=None)
    assert a.jwt_secret != b.jwt_secret


def test_production_keeps_defaults_so_startup_refuses_them():
    s = Settings(app_env="production", jwt_secret="change-me", admin_password="admin123", _env_file=None)
    assert s.jwt_secret == "change-me"  # not replaced: the startup check refuses it instead
    problems = s.security_problems()
    assert any("JWT_SECRET" in p for p in problems) and any("ADMIN_PASSWORD" in p for p in problems)


def test_a_forged_token_with_the_published_secret_is_rejected():
    import jwt
    from fastapi.testclient import TestClient

    from app.main import app

    forged = jwt.encode({"sub": "admin", "role": "admin"}, "replace-with-a-long-random-string", algorithm="HS256")
    r = TestClient(app).get("/api/admin/teams", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401
