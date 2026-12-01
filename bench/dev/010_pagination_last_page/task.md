Users complain that the last few search results are never shown. With 23 results and 10 per page the UI shows
"page 1 of 2" and the last 3 results are unreachable. With exactly 20 results it is fine.

Pages are 1-based. Requesting a page past the end should return an empty list of items (not crash).
`Page.has_next` must be correct on every page.
