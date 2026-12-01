from checkout.cart import Cart


def test_net():
    c = Cart("DE")
    c.add(10, 3)
    assert c.net() == 30


def test_us_has_no_tax():
    c = Cart("US")
    c.add(100)
    assert c.total() == 100
