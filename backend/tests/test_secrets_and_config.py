import pytest
from app.core.config import Settings

def test_secrets_development_defaults_allowed(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    s = Settings()
    s.ENVIRONMENT = "development"
    # Should not raise in development
    s.validate_production_secrets()

def test_secrets_production_missing_gemini_raises(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("SECRET_KEY", "real_production_secret_key_12345")
    s = Settings()
    s.ENVIRONMENT = "production"
    s.GEMINI_API_KEY = ""
    s.SECRET_KEY = "real_production_secret_key_12345"
    with pytest.raises(RuntimeError, match="Missing required production secret"):
        s.validate_production_secrets()

def test_secrets_production_missing_secret_key_raises(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("GEMINI_API_KEY", "valid_key")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    s = Settings()
    s.ENVIRONMENT = "production"
    s.GEMINI_API_KEY = "valid_key"
    s.SECRET_KEY = "insecure_dev_secret"
    with pytest.raises(RuntimeError, match="Missing required production secret"):
        s.validate_production_secrets()
