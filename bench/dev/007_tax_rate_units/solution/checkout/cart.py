from checkout.rates import rate_for
from checkout.tax import tax_amount


class Cart:
    def __init__(self, country):
        self.country = country
        self.lines = []

    def add(self, price, qty=1):
        self.lines.append((price, qty))

    def net(self):
        return sum(p * q for p, q in self.lines)

    def total(self):
        net = self.net()
        return round(net + tax_amount(net, rate_for(self.country) * 100), 2)
