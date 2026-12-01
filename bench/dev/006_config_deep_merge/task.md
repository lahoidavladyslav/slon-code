When a user config overrides only `database.port`, the app can no longer connect: `database.host` disappears.

defaults:
```
{"database": {"host": "localhost", "port": 5432}, "debug": False}
```
user config `{"database": {"port": 6543}}` → effective config should be
`{"database": {"host": "localhost", "port": 6543}, "debug": False}`.

Nested sections should be merged at any depth; user values win; the defaults dict must not be modified.
