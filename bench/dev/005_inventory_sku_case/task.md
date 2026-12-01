Warehouse staff report that reserving items sometimes says "unknown SKU" even though the item is in stock.
It seems to happen when the SKU is typed in lowercase, e.g. `reserve("ab-12", 2)`, while `reserve("AB-12", 2)` works.

SKUs are case-insensitive everywhere in our system. Please fix it so reserving works regardless of case
and the stock level goes down correctly.
