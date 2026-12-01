Profile page returns 500 for users without a nickname:

```
Traceback (most recent call last):
  File "app/profile.py", line 4, in display_name
    nick = user["nickname"]
KeyError: 'nickname'
```

If there is no nickname (missing key, `None` or empty string) we should show `"First Last"` instead.
