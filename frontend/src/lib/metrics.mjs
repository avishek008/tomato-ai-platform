export function period(days, now = new Date()) {
  const start = new Date(now);
  start.setUTCHours(0, 0, 0, 0);
  start.setUTCDate(start.getUTCDate() - days + 1);
  return { start: start.toISOString(), end: now.toISOString() };
}
export function series(rows, start, days, field) {
  const data = new Map(rows.map((r) => [r.day, r[field]]));
  return Array.from({ length: days }, (_, i) => {
    const day = new Date(Date.parse(start) + i * 86400000)
      .toISOString()
      .slice(0, 10);
    return { day, value: Number(data.get(day) ?? 0) };
  });
}
export function money(amount) {
  const n = Number(amount);
  return (
    "₹" +
    n.toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: n > 0 && n < 1 ? 12 : 2,
    })
  );
}
export function percent(value) {
  return value == null ? "—" : (100 * value).toFixed(1) + "%";
}
