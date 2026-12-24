a used-up limit at each outside call
Input: a copy of new-68613 for each outside call. A plain run first records the outside calls (gh). Then for n = 1, 2, ... the n-th outside call and every
later one answer "API rate limit exceeded"; the read of the reset time answers with a reset one hour ahead.
Expected each time: exit 3 (GitHub limit), nothing filed, no stub, no waiting inside the run. One line per n: limit-used-up-<n>.
Known from reading: calls with wait=True sleep until the reset instead of stopping with 3; open_prs.py calls gh itself, so its limit is "could not decide" (2).
