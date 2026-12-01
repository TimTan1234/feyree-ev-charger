import os
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

os.environ.setdefault("MOCK_MODE", "true")
os.environ.setdefault("DP_MAPPING_PATH", str(ROOT / "config" / "dp_mapping.yaml"))
os.environ.setdefault("CONTROL_DEBOUNCE_SECONDS", "1")
os.environ.setdefault("MOCK_TICK_SECONDS", "0.05")
os.environ.setdefault("MOCK_SPEED", "60")
os.environ.setdefault("API_TOKEN", "")
os.environ.setdefault("BYD_ENABLED", "true")
os.environ.setdefault("MOCK_VEHICLE_POLL_SECONDS", "1")
os.environ.setdefault("BYD_REFRESH_COOLDOWN_SECONDS", "1")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="evtest-"))

# Tests must not depend on the developer's local .env (credentials, VEHICLE_PROVIDER=byd, ...)
from app.settings import Settings  # noqa: E402

Settings.model_config["env_file"] = None
