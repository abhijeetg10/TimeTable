import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).resolve().parent.parent.parent

# Load local .env file if available (check project root and backend directory)
for _env_file in (BASE_DIR / ".env", BASE_DIR.parent / ".env"):
    if _env_file.exists():
        load_dotenv(_env_file, override=False)

class Settings:
    PROJECT_NAME: str = "RIT IT Department Timetable System"
    API_V1_STR: str = "/api/v1"
    
    # Base directory (backend)
    BASE_DIR: Path = BASE_DIR
    # Project root directory
    PROJECT_ROOT: Path = BASE_DIR.parent
    
    # Uploads directory
    UPLOAD_DIR: Path = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "app" / "uploads")))
    
    # Database URL: Supports SQLite default or PostgreSQL via environment variable
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        f"sqlite:///{BASE_DIR}/timetable.db"
    )
    
    # Path to original uploaded load sheet (defaults to sample_data or project-root relative path)
    DEFAULT_EXCEL_PATH: str = os.getenv(
        "EXCEL_PATH",
        str(BASE_DIR.parent / "sample_data" / "Load Sheet.xlsx" if (BASE_DIR.parent / "sample_data" / "Load Sheet.xlsx").exists() else BASE_DIR.parent / "Load Sheet.xlsx")
    )

    # Google Gemini API Key for Copilot & AI Scheduling Assistant (read ONLY from env)
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

    # Application Secret Key for JWT / Auth sessions
    SECRET_KEY: str = os.getenv("SECRET_KEY", "insecure_dev_secret_change_in_production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440")) # 24h

    # Runtime Environment
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")

    def validate_production_secrets(self) -> None:
        """
        Fails clearly at startup if required secrets are missing.
        In production, GEMINI_API_KEY and a production-grade SECRET_KEY are strictly mandatory.
        """
        is_prod = self.ENVIRONMENT.lower() in ["production", "prod"]
        missing = []
        if is_prod:
            if not self.GEMINI_API_KEY:
                missing.append("GEMINI_API_KEY")
            if not os.getenv("SECRET_KEY") or self.SECRET_KEY.startswith("insecure_dev_"):
                missing.append("SECRET_KEY (must be explicitly provided in production)")
        if missing:
            raise RuntimeError(
                f"FATAL STARTUP ERROR: Missing required production secret(s): {', '.join(missing)}. "
                f"Please define them in your environment variables or secure .env file."
            )

settings = Settings()

