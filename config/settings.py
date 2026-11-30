import os
from pathlib import Path


APP_NAME = "Business Operations Manager"

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_ROOT = (
    Path(os.environ["LOCALAPPDATA"])
    / "BusinessOperationsManager"
)

DATABASE_DIR = DATA_ROOT / "database"
DOCUMENT_DIR = DATA_ROOT / "documents"
BACKUP_DIR = DATA_ROOT / "backups"
LOG_DIR = DATA_ROOT / "logs"

DATABASE_PATH = DATABASE_DIR / "business_data.db"

def ensure_data_directories():
    directories = [
        DATABASE_DIR,
        DOCUMENT_DIR,
        BACKUP_DIR,
        LOG_DIR,
        DOCUMENT_DIR / "invoices",
        DOCUMENT_DIR / "receipts",
        DOCUMENT_DIR / "identity",
        DOCUMENT_DIR / "contracts",
        DOCUMENT_DIR / "banking",
        DOCUMENT_DIR / "other",
    ]

    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
