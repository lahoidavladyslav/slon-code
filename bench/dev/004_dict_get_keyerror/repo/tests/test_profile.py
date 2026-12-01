from app.profile import display_name


def test_nickname_wins():
    assert display_name({"nickname": "neo", "first_name": "Thomas", "last_name": "Anderson"}) == "neo"
