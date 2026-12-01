Blog URLs look broken. `slugify("Hello, World!  Again")` returns `"hello,-world!--again"`,
expected `"hello-world-again"`.

A slug must contain only lowercase letters `a-z`, digits and single dashes, with no dash at the start or end.
The visible test `tests/test_text.py::test_slugify_basic` shows the failure.
