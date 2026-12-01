from shop.price import discount, with_tax


def test_discount():
    assert discount(200, 10) == 180


def test_with_tax():
    assert with_tax(10) == 12.0
