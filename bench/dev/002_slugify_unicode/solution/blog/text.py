import re


def slugify(title):
    """Turn a post title into a URL slug."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def excerpt(body, length=40):
    if len(body) <= length:
        return body
    return body[: length - 1].rstrip() + "…"
