# page() drops the last item of each page

`page(list(range(10)), 0, 3)` returns `[0, 1]`. Expected: `[0, 1, 2]`.
