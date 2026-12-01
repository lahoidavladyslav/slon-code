from dataclasses import dataclass


@dataclass
class Page:
    items: list
    number: int
    total_pages: int

    @property
    def has_next(self):
        return self.number < self.total_pages


def paginate(items, page, per_page=10):
    if page < 1 or per_page < 1:
        raise ValueError("page and per_page must be >= 1")
    total_pages = (len(items) + per_page - 1) // per_page
    start = (page - 1) * per_page
    return Page(items[start : start + per_page], page, total_pages)
