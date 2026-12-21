# The form-filling bench

Practice pages, one per kind of control a job application form is made of, filled by the
real Visaly helper in a real browser (`tests/test_bench.py`, run with `JA_TEST_RENDER=1`).

Each page keeps its controls' values in its own state, as React and Vue pages do: a value
counts only when the page itself took it (an event it listens to, an option pressed), never
because the box shows some text. `<script id="expect">` holds the answers Visaly is given
and what each control should read afterwards; `bench.js` gives every page `benchRead()`.

Add a page when a real form fails: copy the control's markup and behaviour (no employer
names or candidate data), add it to `CONTROLS` in the test, and fix `fill.js` until it holds.
