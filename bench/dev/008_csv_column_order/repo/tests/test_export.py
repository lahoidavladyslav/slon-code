from datetime import date

from export.csv_export import export_users
from export.models import User


def test_header():
    out = export_users([])
    assert out.splitlines()[0] == "id,name,email,created"


def test_one_row_count():
    out = export_users([User(1, "A", "a@x", date(2024, 1, 1))])
    assert len(out.splitlines()) == 2
