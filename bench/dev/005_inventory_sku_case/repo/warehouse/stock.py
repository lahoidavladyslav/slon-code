from warehouse.catalog import Catalog


class UnknownSku(KeyError):
    pass


class OutOfStock(Exception):
    pass


class Stock:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.levels = {}

    def receive(self, sku, qty):
        if not self.catalog.exists(sku):
            raise UnknownSku(sku)
        self.levels[sku] = self.levels.get(sku, 0) + qty

    def reserve(self, sku, qty):
        if not self.catalog.exists(sku) or sku not in self.levels:
            raise UnknownSku(sku)
        if self.levels[sku] < qty:
            raise OutOfStock(sku)
        self.levels[sku] -= qty
        return self.levels[sku]

    def level(self, sku):
        return self.levels.get(sku, 0)
