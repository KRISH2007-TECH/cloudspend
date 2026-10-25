from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_DIR / "cloudspend.db"
DEMO_SEED = 42
DEFAULT_DAYS = 120
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
