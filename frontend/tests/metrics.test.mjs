import test from "node:test";
import assert from "node:assert/strict";
import { money, percent, series, period } from "../src/lib/metrics.mjs";
test("UTC inclusive calendar start", () =>
  assert.equal(
    period(7, new Date("2026-01-01T01:15:00Z")).start,
    "2025-12-26T00:00:00.000Z",
  ));
test("sparse days", () =>
  assert.deepEqual(
    series([{ day: "2026-01-02", tokens: 4 }], "2026-01-01", 3, "tokens").map(
      (p) => p.value,
    ),
    [0, 4, 0],
  ));
test("fractional INR", () => assert.equal(money("0.000560000000"), "₹0.00056"));
test("empty and zero rates", () => {
  assert.equal(percent(null), "—");
  assert.equal(percent(0), "0.0%");
});
