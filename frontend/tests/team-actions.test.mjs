import test from "node:test";
import assert from "node:assert/strict";
import { teamChange, keyMetadata, keyPath } from "../src/lib/team-actions.mjs";
const id = "12345678-1234-1234-1234-123456789abc",
  key = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
test("preserve zero and trim names", () =>
  assert.deepEqual(teamChange(" Demo ", "0"), { name: "Demo", rpm: 0 }));
test("reject invalid limits", () => {
  for (const rpm of ["", "1.1", "-1", "2147483648", "1e2"])
    assert.throws(() => teamChange("Test", rpm));
});
test("team-scoped key mutations", () => {
  for (const op of ["rotate", "revoke", "rename"])
    assert.equal(
      keyPath(id, key, op),
      "teams/" + id + "/keys/" + key + (op === "rename" ? "" : "/" + op),
    );
});
test("invalid paths", () => {
  assert.throws(() => keyPath(id, "../", "rotate"));
  assert.throws(() => keyPath(id, key, "delete"));
});
test("exclude secrets", () =>
  assert.ok(
    !("api_key" in keyMetadata({ team_id: id, api_key: "sample" }, id)),
  ));
test("foreign key metadata", () =>
  assert.throws(() => keyMetadata({ team_id: key }, id)));
