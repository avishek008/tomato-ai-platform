function decimal(raw) {
  const v = String(raw).trim();
  const m = /^(-?)([0-9]+)(?:[.]([0-9]+))?[eE]-([0-9]{1,2})$/.exec(v);
  if (!m) return v;
  const digits = m[2] + (m[3] || "");
  const i = m[2].length - Number(m[4]);
  return (
    m[1] +
    (i <= 0
      ? "0." + "0".repeat(-i) + digits
      : digits.slice(0, i) + "." + digits.slice(i))
  );
}
export function units(raw) {
  const s = decimal(raw);
  if (!/^\d+(?:\.\d{1,12})?$/.test(s)) throw new Error("Invalid INR value.");
  const [whole, frac = ""] = s.split(".");
  return BigInt(whole + frac.padEnd(12, "0"));
}
export function rupees(raw) {
  const [whole, frac = ""] = decimal(raw).split(".");
  return (
    (whole.startsWith("-") ? "−₹" : "₹") +
    BigInt(whole.replace("-", "")).toLocaleString("en-IN") +
    "." +
    frac.replace(/0+$/, "").padEnd(2, "0")
  );
}
export function limits(inr, tokens, b) {
  const amount = inr.trim(),
    count = tokens.trim();
  if (!/^\d{1,12}(?:\.\d{1,6})?$/.test(amount))
    throw new Error("Use up to 12 INR digits and 6 decimal places.");
  if (!/^\d+$/.test(count) || !Number.isSafeInteger(Number(count)))
    throw new Error("Enter a whole token limit up to 9007199254740991.");
  if (
    units(amount) !== units(b.budget_inr) &&
    units(amount) < units(b.spent_inr) + units(b.reserved_inr)
  )
    throw new Error("INR limit is below spent plus reserved funds.");
  if (
    ![b.used_tokens, b.reserved_tokens, b.token_budget].every(
      Number.isSafeInteger,
    )
  )
    throw new Error("This token balance exceeds browser precision.");
  if (
    Number(count) !== b.token_budget &&
    BigInt(count) < BigInt(b.used_tokens) + BigInt(b.reserved_tokens)
  )
    throw new Error("Token limit is below used plus reserved tokens.");
  const patch = {};
  if (units(amount) !== units(b.budget_inr)) patch.budget_inr = amount;
  if (Number(count) !== b.token_budget) patch.token_budget = Number(count);
  return patch;
}
export function topics(text) {
  const list = text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (list.length > 128 || list.some((s) => s.length > 150))
    throw new Error("Use up to 128 topics of at most 150 characters each.");
  if (
    new Set(list.map((s) => s.normalize("NFKC").toLowerCase())).size !==
    list.length
  )
    throw new Error("Remove duplicate topics.");
  return list;
}
