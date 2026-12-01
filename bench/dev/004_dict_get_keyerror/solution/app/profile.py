def display_name(user):
    """Name shown on the profile page."""
    nick = user.get("nickname")
    if nick:
        return nick
    return f"{user['first_name']} {user['last_name']}"
