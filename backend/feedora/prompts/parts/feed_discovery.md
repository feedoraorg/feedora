# Feed discovery: the repair call

When none of the lists the model answered can be used, `repair` is sent once
after the first prompt and its answer, with what failed for each list.

## repair

None of these lists can be used. The reader ran your rules on the page and
found: ${failures} Answer again with rules that work on the outline above, in
the same JSON and with no other text.

## failure

List ${number}: ${problem}.
