from dataclasses import dataclass
from datetime import date


@dataclass
class User:
    id: int
    name: str
    email: str
    created: date
