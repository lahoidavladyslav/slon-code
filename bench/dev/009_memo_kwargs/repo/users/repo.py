from users.cache import memoize

DB = {5: {"id": 5, "name": "Eve", "email": "eve@example.com"}}
LOADS = []


@memoize
def get_user(user_id, include_email=False):
    LOADS.append(user_id)
    row = DB[user_id]
    user = {"id": row["id"], "name": row["name"]}
    if include_email:
        user["email"] = row["email"]
    return user
