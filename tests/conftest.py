"""כל טסט רץ על עותק טרי של נתוני הזרע בתיקייה זמנית (שם נבנה בסיס נתונים חדש), כדי לא לשנות את data/."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def fresh_data(tmp_path, monkeypatch):
    import tools
    for name in ("budget_plan.csv", "vendors_market.csv", "expenses.csv"):
        shutil.copy(ROOT / "data" / name, tmp_path / name)
    monkeypatch.setattr(tools, "DATA_DIR", tmp_path)
    yield tmp_path
