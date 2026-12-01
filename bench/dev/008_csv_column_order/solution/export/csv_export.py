import csv
import io

from export.fields import FIELD_ORDER
from export.serializer import serialize


def export_users(users):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(FIELD_ORDER)
    for user in users:
        data = serialize(user)
        writer.writerow([data[f] for f in FIELD_ORDER])
    return buf.getvalue()
