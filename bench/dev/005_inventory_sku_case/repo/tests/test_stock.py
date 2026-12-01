from warehouse.catalog import Catalog
from warehouse.stock import Stock


def make():
    c = Catalog()
    c.add("AB-12", "Bolt")
    s = Stock(c)
    s.receive("AB-12", 10)
    return s


def test_reserve_upper():
    s = make()
    assert s.reserve("AB-12", 3) == 7
