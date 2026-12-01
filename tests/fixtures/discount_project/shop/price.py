"""Pricing helpers for the shop."""

TAX_RATE = 0.2


def discount(total, percent):
    """Return the total after a percentage discount (percent is 0..100)."""
    return total - total * percent


def with_tax(amount):
    return round(amount * (1 + TAX_RATE), 2)
