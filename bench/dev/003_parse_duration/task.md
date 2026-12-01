Timer shows absurd values. `parse_duration("1h30m")` returns `111600` seconds, expected `5400`.

```
>>> from timer.duration import parse_duration
>>> parse_duration("1h30m")
111600
>>> parse_duration("45s")
45
```
