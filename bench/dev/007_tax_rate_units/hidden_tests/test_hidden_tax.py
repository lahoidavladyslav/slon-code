from checkout.cart import Cart
from checkout.tax import tax_amount


def test_de_total():
    c = Cart("DE")
    c.add(100)
    assert c.total() == 119.00


def test_fr_multiple_lines():
    c = Cart("FR")
    c.add(10, 2)
    c.add(5)
    assert c.total() == 30.00


def test_unknown_country_no_tax():
    c = Cart("ZZ")
    c.add(50)
    assert c.total() == 50


def test_tax_amount_contract_unchanged():
    assert tax_amount(200, 10) == 20
