from warehouse.catalog import Catalog, normalize_sku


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
        sku = normalize_sku(sku)
        self.levels[sku] = self.levels.get(sku, 0) + qty

    def reserve(self, sku, qty):
        key = normalize_sku(sku)
        if not self.catalog.exists(sku) or key not in self.levels:
            raise UnknownSku(sku)
        if self.levels[key] < qty:
            raise OutOfStock(sku)
        self.levels[key] -= qty
        return self.levels[key]

    def level(self, sku):
        return self.levels.get(normalize_sku(sku), 0)
