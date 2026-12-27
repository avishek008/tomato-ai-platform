import { period } from "./metrics.mjs";

export type Team = {
  id: string;
  name: string;
  is_active: boolean;
  rpm: number;
  token_budget: number;
  budget_inr: string;
  routing_policy: string;
};
export type Metrics = {
  traced_requests: number;
  successes: number;
  errors: number;
  cancelled: number;
  rejected: number;
  spent_inr: string;
  used_tokens: number;
  success_rate: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  cache_hit_rate: number | null;
  streams: number;
  fallbacks: number;
};
export type Provider = Metrics & { provider: string | null };
export type Report = {
  summary: Metrics;
  daily: (Metrics & { day: string })[];
  providers: Provider[];
  start: string;
  end: string;
};
export class Denied extends Error {}
export async function get<T>(
  token: string,
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const res = await fetch((token==="workspace"?"/workspace/":"/api/admin/") + path, {
    headers: { Authorization: "Bearer " + token },
    cache: "no-store",
    redirect: "error",
    signal,
  });
  if (res.status === 401)
    throw new Denied("The control plane rejected this token.");
  if (!res.ok || !res.headers.get("content-type")?.includes("application/json"))
    throw new Error(
      "Admin API unavailable. Check port 8001 and the server configuration.",
    );
  return res.json();
}
export async function teams(token: string, signal?: AbortSignal) {
  const rows: Team[] = [];
  let cursor: string | null = null;
  const seen = new Set<string>();
  do {
    const page: { items: Team[]; next_cursor: string | null } = await get(
      token,
      "teams?limit=100" +
        (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
      signal,
    );
    rows.push(...page.items);
    cursor = page.next_cursor;
    if (cursor && seen.has(cursor)) throw new Error("Team pagination failed.");
    if (cursor) seen.add(cursor);
  } while (cursor);
  return rows.sort((a, b) => a.name.localeCompare(b.name));
}
export async function report(
  token: string,
  team: string,
  days: number,
  signal: AbortSignal,
): Promise<Report> {
  const range = period(days);
  const params = new URLSearchParams(range);
  if (team) params.set("team_id", team);
  const read = <T>(name: string) =>
    get<T>(token, "analytics/" + name + "?" + params, signal);
  const [summary, daily, providers] = await Promise.all([
    read<Metrics>("summary"),
    read<{ items: Report["daily"] }>("daily"),
    read<{ items: Provider[] }>("providers"),
  ]);
  return {
    ...range,
    summary,
    daily: daily.items,
    providers: providers.items.sort(
      (a, b) => b.traced_requests - a.traced_requests,
    ),
  };
}
