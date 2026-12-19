"""Central configuration. Secrets are generated once and kept in data/."""
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")


def _persisted(path: Path, make):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text().strip()
    value = make()
    path.write_text(value)
    return value


def load_config(overrides=None):
    data_dir = Path(os.getenv("EVM_DATA_DIR") or ROOT / "data")
    if overrides and overrides.get("DATA_DIR"):
        data_dir = Path(overrides["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = {
        "ROOT": ROOT,
        "DATA_DIR": data_dir,
        "DB_PATH": data_dir / "evm.db",
        "BACKUP_DIR": data_dir / "backups",
        "MODEL_DIR": data_dir / "models",
        "SETTINGS_FILE": data_dir / "settings.json",
        "SECRET_KEY": _persisted(data_dir / "secret_key.txt", lambda: secrets.token_hex(32)),
        "FACE_KEY": _persisted(data_dir / "face_key.txt", lambda: Fernet.generate_key().decode()),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Strict",
        "PERMANENT_SESSION_LIFETIME": 2 * 60 * 60,
        "MAX_CONTENT_LENGTH": 6 * 1024 * 1024,
        "ADMIN_USERNAME": os.getenv("ADMIN_USERNAME", "admin"),     # legacy single-admin name (becomes admin1 on upgrade)
        "ADMIN_PASSWORD": os.getenv("ADMIN_PASSWORD", "Admin@12345"),
        "ADMIN_PASSWORDS": {1: os.getenv("ADMIN1_PASSWORD", os.getenv("ADMIN_PASSWORD", "Admin1@12345")),
                            2: os.getenv("ADMIN2_PASSWORD", "Admin2@12345"),
                            3: os.getenv("ADMIN3_PASSWORD", "Admin3@12345")},
        "ADMIN_IDLE_TIMEOUT": int(os.getenv("ADMIN_IDLE_TIMEOUT", "900")),    # seconds without activity before sign-out
        "APPROVAL_TTL": int(os.getenv("APPROVAL_TTL", "1800")),              # seconds an approval request stays valid
        "SERIAL_PORT": os.getenv("SERIAL_PORT", "").strip(),
        "SERIAL_BAUD": int(os.getenv("SERIAL_BAUD", "115200")),
        "FACE_THRESHOLD": float(os.getenv("FACE_THRESHOLD", "0.363")),
        "HOST": os.getenv("HOST", "127.0.0.1"),
        "PORT": int(os.getenv("PORT", "5000")),
        "TESTING": False,
        "VERIFY_WINDOW": 600,   # seconds a voter has to finish verification
        "BALLOT_WINDOW": 180,   # seconds to choose a candidate once authorized
        "MAX_ATTEMPTS": 3,      # face and fingerprint attempts per voting session
        "MAX_TEMPLATE_ID": 127, # Arduino search range used by the firmware
    }
    if overrides:
        cfg.update(overrides)
    for key in ("DATA_DIR", "BACKUP_DIR", "MODEL_DIR"):
        Path(cfg[key]).mkdir(parents=True, exist_ok=True)
    return cfg
