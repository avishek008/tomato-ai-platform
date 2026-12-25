import test from "node:test";
import assert from "node:assert/strict";
import { rupees, limits, topics } from "../src/lib/policy.mjs";
const b = {
  budget_inr: "1000.000000",
  spent_inr: "0.100000000001",
  reserved_inr: "0.2",
  used_tokens: 9,
  reserved_tokens: 1,
  token_budget: 100,
};
test("preserve small negative balances", () =>
  assert.equal(rupees("-0.000000000001"), "−₹0.000000000001"));
test("group INR", () => assert.equal(rupees("120000.000000"), "₹1,20,000.00"));
test("exact fractional hold", () =>
  assert.throws(() => limits("0.3", "100", b)));
test("patch only changed fields", () =>
  assert.deepEqual(limits("1000", "10", b), { token_budget: 10 }));
test("decimal string retained", () =>
  assert.deepEqual(limits("0.300001", "100", b), { budget_inr: "0.300001" }));
test("reject ambiguous amounts", () => {
  for (const v of ["", "-1", "1e2", "1.0000001"])
    assert.throws(() => limits(v, "100", b));
});
test("honor token reservations", () =>
  assert.throws(() => limits("1000", "9", b)));
test("unsafe integer", () =>
  assert.throws(() => limits("1000", "9007199254740993", b)));
test("normalize topic lines", () =>
  assert.deepEqual(topics(" sports \n\n demo "), ["sports", "demo"]));
test("reject duplicate topics", () =>
  assert.throws(() => topics("Sports\nＳports")));
test("decimal exponents", () => {
  assert.equal(rupees("0E-12"), "₹0.00");
  assert.equal(rupees("1.23E-7"), "₹0.000000123");
});
test("allow independent updates when over budget", () =>
  assert.deepEqual(limits("1000", "200", { ...b, spent_inr: "1200" }), {
    token_budget: 200,
  }));
