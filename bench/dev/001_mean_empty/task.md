`mean([])` crashes our dashboard:

```
Traceback (most recent call last):
  File "dashboard.py", line 12, in render
    avg = mean(values)
  File "stats/basic.py", line 6, in mean
    return sum(values) / len(values)
ZeroDivisionError: division by zero
```

For an empty input `mean` should return `None` (the dashboard shows "n/a" then). Other inputs must keep working.
