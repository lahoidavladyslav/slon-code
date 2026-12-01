import csv
import io
from datetime import date

from export.csv_export import export_users
from export.models import User


def test_rows_match_header():
    users = [User(7, "Ann", "ann@example.com", date(2024, 1, 2)), User(8, "Bo, Jr.", "bo@x.org", date(2023, 5, 6))]
    rows = list(csv.DictReader(io.StringIO(export_users(users))))
    assert rows[0] == {"id": "7", "name": "Ann", "email": "ann@example.com", "created": "2024-01-02"}
    assert rows[1]["name"] == "Bo, Jr." and rows[1]["id"] == "8"


def test_exact_text():
    out = export_users([User(7, "Ann", "ann@example.com", date(2024, 1, 2))])
    assert out == "id,name,email,created\n7,Ann,ann@example.com,2024-01-02\n"
