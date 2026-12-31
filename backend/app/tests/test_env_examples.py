"""
Regression test for a real bug: both .env.example files were once emptied, so
nobody could follow the README. They must list every setting the code reads.
"""

import re
from pathlib import Path

from app.config import Settings

ROOT = Path(__file__).resolve().parents[3]
BACKEND_EXAMPLE = ROOT / "backend" / ".env.example"
FRONTEND_EXAMPLE = ROOT / "frontend" / ".env.example"


def _names(path):
    return set(re.findall(r"(?m)^([A-Z_]+)=", path.read_text(encoding="utf-8")))


def test_backend_example_lists_every_setting():
    assert _names(BACKEND_EXAMPLE) == {field.alias for field in Settings.model_fields.values()}


def test_backend_example_is_valid():
    settings = Settings(_env_file=BACKEND_EXAMPLE)
    assert settings.app_env == "development"
    assert settings.python_tool_enabled is False


def test_frontend_example_lists_every_setting():
    source = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "frontend" / "src").rglob("*.ts*"))
    assert _names(FRONTEND_EXAMPLE) == set(re.findall(r"import\.meta\.env\.(VITE_\w+)", source))


def test_examples_hold_no_real_keys():
    text = BACKEND_EXAMPLE.read_text(encoding="utf-8") + FRONTEND_EXAMPLE.read_text(encoding="utf-8")
    assert not re.search(r"AIza[\w-]{35}|-----BEGIN|JWT_SECRET_KEY=(?!change-me)", text)
