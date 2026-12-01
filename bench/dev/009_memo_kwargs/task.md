The admin page calls `get_user(5, include_email=True)` but the result has no `email` key when the same user
was fetched before without the flag. Looks like some caching issue — restarting the app "fixes" it.

Expected: `get_user(5)` → no email, `get_user(5, include_email=True)` → with email, in any call order.
The cache must still avoid repeated loads for identical calls.
