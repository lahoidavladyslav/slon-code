def slugify(title):
    """Turn a post title into a URL slug."""
    return title.strip().lower().replace(" ", "-")


def excerpt(body, length=40):
    if len(body) <= length:
        return body
    return body[: length - 1].rstrip() + "…"
