Weird bug in the CMS: after tagging one article, a *new* article created without tags already has those tags.
It only happens within one process; after a restart new articles are clean again.

```
a = Article("First")
a.tag("python")
b = Article("Second")
b.tags   # -> ['python']  (expected [])
```
