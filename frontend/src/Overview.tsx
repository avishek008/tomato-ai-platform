import { Activity, CheckCircle2, Coins, IndianRupee } from "lucide-react";
import { useState } from "react";
import type { Report } from "./lib/api";
import { money, series, percent } from "./lib/metrics.mjs";
import {
  AreaChart,
  Area,
  ResponsiveContainer,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from "recharts";
const fmt = (value: number) => value.toLocaleString("en-IN");
const label = (day: string) =>
  new Date(day + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
export default function Overview({
  data,
  days,
}: {
  data: Report;
  days: number;
}) {
  const [metric, choose] = useState("traced_requests");
  const m = data.summary;
  const points = series(data.daily, data.start, days, metric);
  const latency = (value: number | null) =>
    value == null ? "—" : value.toLocaleString("en-IN", {maximumFractionDigits: 1}) + " ms";
  const cards = [
    {
      name: "Requests",
      val: fmt(m.traced_requests),
      icon: Activity,
      color: "#e24b2c",
      hint: fmt(m.streams) + " streamed",
    },
    {
      name: "Success rate",
      val: percent(m.success_rate),
      icon: CheckCircle2,
      color: "#0a8865",
      hint: fmt(m.successes) + " successful",
    },
    {
      name: "Tokens used",
      val: fmt(m.used_tokens),
      icon: Coins,
      color: "#7951bf",
      hint: "Settled usage",
    },
    {
      name: "Total spend",
      val: money(m.spent_inr),
      icon: IndianRupee,
      color: "#b86c08",
      hint: "Settled cost in INR",
    },
    {
      name: "P50 latency",
      val: latency(m.p50_ms),
      icon: Activity,
      color: "#2563eb",
      hint: "Median request duration",
    },
    {
      name: "P95 latency",
      val: latency(m.p95_ms),
      icon: Activity,
      color: "#7853bc",
      hint: "95th percentile duration",
    },
    {
      name: "Error rate",
      val: percent(m.traced_requests ? m.errors / m.traced_requests : null),
      icon: Activity,
      color: "#bc4735",
      hint: fmt(m.errors) + " errors across all requests",
    },
    {
      name: "Cache hit rate",
      val: percent(m.cache_hit_rate),
      icon: CheckCircle2,
      color: "#0a8865",
      hint: "Eligible cache lookups",
    },
  ];
  const states: [string, number, string][] = [
    ["Successful", m.successes, "#159873"],
    ["Rejected", m.rejected, "#efaa38"],
    ["Errors", m.errors, "#fa593b"],
    ["Cancelled", m.cancelled, "#a4a9ba"],
  ];
  let total = 0;
  const ring = states
    .map(([, n, color]) => {
      const start = total;
      total += (n * 100) / (m.traced_requests || 1);
      return color + " " + start + "% " + total + "%";
    })
    .join(",");
  return (
    <>
      <section className="kpis">
        {cards.map(({ name, val, icon: Icon, color, hint }) => (
          <div className="card kpi" key={name}>
            <div>
              {name}
              <span style={{ color, background: color + "12" }}>
                <Icon size={18} />
              </span>
            </div>
            <strong>{val}</strong>
            <small>{hint}</small>
          </div>
        ))}
      </section>
      <section className="plots">
        <div className="card plot">
          <div className="row">
            <h2>Daily activity</h2>
            <div className="switch">
              {[
                ["traced_requests", "Requests"],
                ["used_tokens", "Tokens"],
              ].map(([k, v]) => (
                <button
                  aria-pressed={metric === k}
                  key={k}
                  onClick={() => choose(k)}
                >
                  {v}
                </button>
              ))}
            </div>
          </div>
          <div className="chart">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                data={points}
                margin={{ top: 8, right: 18, bottom: 0, left: 0 }}
              >
                <defs>
                  <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#ff603d" stopOpacity={0.26} />
                    <stop
                      offset="100%"
                      stopColor="#ff603d"
                      stopOpacity={0.01}
                    />
                  </linearGradient>
                </defs>
                <CartesianGrid
                  vertical={false}
                  strokeDasharray="4 4"
                  stroke="#e9e9ed"
                />
                <XAxis
                  dataKey="day"
                  tickFormatter={label}
                  minTickGap={22}
                  tickMargin={10}
                  axisLine={false}
                  tickLine={false}
                  fontSize={11}
                />
                <YAxis
                  width={44}
                  tickFormatter={(v) =>
                    Intl.NumberFormat("en", { notation: "compact" }).format(v)
                  }
                  allowDecimals={false}
                  axisLine={false}
                  tickLine={false}
                  fontSize={11}
                />
                <Tooltip
                  labelFormatter={(d) => label(String(d))}
                  contentStyle={{ borderRadius: 10, fontSize: 13 }}
                />
                <Area
                  name={metric === "used_tokens" ? "Tokens" : "Requests"}
                  type="monotone"
                  dataKey="value"
                  strokeWidth={2.5}
                  stroke="#fa5030"
                  fill="url(#fill)"
                  isAnimationActive={false}
                  dot={days === 7 ? { r: 3, fill: "white" } : false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="card plot">
          <h2>Request outcomes</h2>
          <div
            className="ring"
            style={{
              background: m.traced_requests
                ? "conic-gradient(" + ring + ")"
                : "#eceef1",
            }}
          >
            <div>
              <b>{percent(m.success_rate)}</b>
              <small>Success</small>
            </div>
          </div>
          <div className="legend">
            {states.map(([title, count, color]) => (
              <div key={title}>
                <i style={{ background: color }} />
                {title}
                <b>{fmt(count)}</b>
              </div>
            ))}
          </div>
        </div>
      </section>
    </>
  );
}
