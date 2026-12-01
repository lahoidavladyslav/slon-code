def normalize_sku(sku):
    return sku.strip().upper()


class Catalog:
    def __init__(self):
        self._items = {}

    def add(self, sku, name):
        self._items[normalize_sku(sku)] = name

    def exists(self, sku):
        return normalize_sku(sku) in self._items
