from cms.tagging import normalize_tags


class Article:
    def __init__(self, title, tags=None):
        self.title = title
        self.tags = list(tags) if tags else []

    def tag(self, *names):
        for t in normalize_tags(names):
            if t not in self.tags:
                self.tags.append(t)
        return self
