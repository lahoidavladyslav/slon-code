Our daily activity report for customers in New York (UTC-5, fixed offset is fine for us) is wrong:
an event at 2024-03-10 23:30 local time is counted on March 11.

`daily_counts(events, tz)` should count events per *local* calendar day of the account's timezone `tz`
(a `datetime.tzinfo`). Event timestamps are Unix seconds (UTC). Result keys are ISO dates (`"2024-03-10"`),
sorted ascending.
