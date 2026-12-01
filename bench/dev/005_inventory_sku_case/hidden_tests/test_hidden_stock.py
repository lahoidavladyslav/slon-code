import pytest

from warehouse.catalog import Catalog
from warehouse.stock import OutOfStock, Stock, UnknownSku


def make():
    c = Catalog()
    c.add("AB-12", "Bolt")
    c.add("cd-34", "Nut")
    return Stock(c)


def test_reserve_any_case():
    s = make()
    s.receive("AB-12", 10)
    assert s.reserve("ab-12", 2) == 8
    assert s.reserve(" Ab-12 ", 3) == 5
    assert s.level("AB-12") == 5
    assert s.level("ab-12") == 5


def test_receive_any_case_accumulates():
    s = make()
    s.receive("cd-34", 1)
    s.receive("CD-34", 2)
    assert s.level("Cd-34") == 3


def test_errors_still_raised():
    s = make()
    s.receive("AB-12", 1)
    with pytest.raises(OutOfStock):
        s.reserve("ab-12", 5)
    with pytest.raises(UnknownSku):
        s.reserve("zz-99", 1)
