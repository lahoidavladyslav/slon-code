def serialize(user):
    return {
        "name": user.name,
        "email": user.email,
        "created": user.created.isoformat(),
        "id": str(user.id),
    }
