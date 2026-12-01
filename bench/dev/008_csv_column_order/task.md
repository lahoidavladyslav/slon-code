The exported CSV is garbage: the header says `id,name,email,created` but the values under `email` are dates
and the names are under `id`. Example row from the export of user 7 "Ann" ann@example.com created 2024-01-02:

```
id,name,email,created
Ann,ann@example.com,2024-01-02,7
```

Please make the export consistent with the header.
