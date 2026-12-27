import {Account, Tools} from "./Workspace";
import TraceExplorer from "./TraceExplorer";
import PromptRegistry from "./PromptRegistry";
import BudgetRouting from "./BudgetRouting";
import TeamManager from "./TeamManager";
import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  ChevronDown,
  KeyRound,
  LayoutDashboard,
  LogOut,
  RefreshCw,
  Search,
  Server,
  Users,
} from "lucide-react";
import { Button } from "./components/ui/button";
import {
  Denied,
  teams,
  report,
  type Report,
  type Team,
  type Provider,
} from "./lib/api";
import { money, percent } from "./lib/metrics.mjs";
import "@fontsource-variable/inter";
import "./index.css";

const Overview = lazy(() => import("./Overview"));
const fmt = (value: number) => value.toLocaleString("en-IN");
const brand = (
  <div className="brand">
    <img src="/tomato.svg" alt="" />
    Tomato <span>AI</span>
  </div>
);
type Session = { token: string; rows: Team[] };
const pages = ["Overview", "Teams", "Providers", "Traces"] as const;
type Page = (typeof pages)[number];
function App() {
  const [session, set] = useState<Session | null>(null);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  if(location.hash!=="#admin")return <Account dashboard={(rows,leave)=><Dashboard session={{token:"workspace",rows}} exit={leave}/>}/>
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const input = e.currentTarget.elements.namedItem(
      "token",
    ) as HTMLInputElement;
    const token = input.value.trim();
    input.value = "";
    if (!/^[a-f0-9]{64}$/.test(token))
      return fail("Enter the 64-character lowercase hexadecimal admin token.");
    wait(true);
    fail("");
    try {
      set({ token, rows: await teams(token, AbortSignal.timeout(15000)) });
    } catch (e) {
      fail(
        e instanceof Denied
          ? e.message
          : "Cannot load teams. Check the control plane on port 8001.",
      );
    } finally {
      wait(false);
    }
  }
  if (session)
    return (
      <Dashboard
        session={session}
        exit={(message = "") => {
          set(null);
          fail(message);
        }}
      />
    );
  return (
    <main className="login">
      <form onSubmit={login} className="card">
        {brand}
        <a href="/">← User sign in</a><h1>Sign in to the control plane</h1>
        <p>Manage teams and monitor gateway usage.</p>
        <label htmlFor="token">Admin token</label>
        <div className="entry">
          <KeyRound size={17} />
          <input
            id="token"
            name="token"
            type="password"
            placeholder="Enter your admin token"
            required
            autoComplete="off"
          />
        </div>
        {error && <p role="alert">{error}</p>}
        <Button className="w-full my-5" disabled={busy}>
          {busy ? "Connecting…" : "Sign in"}
          <ArrowRight size={16} />
        </Button>
        <small>Refreshing or closing this tab signs you out.</small>
      </form>
    </main>
  );
}
function Dashboard({
  session,
  exit,
}: {
  session: Session;
  exit: (message?: string) => void;
}) {
  const [registry, setRegistry] = useState<Team | null>(null);
  const [budget, setBudget] = useState<Team | null>(null);
  const [editing, manage] = useState<Team | null | undefined>(undefined);
  const [page, open] = useState<Page>("Overview");
  const [rows, setRows] = useState(session.rows);
  const member=session.token==="workspace";
  const [team, scope] = useState(member ? session.rows[0]?.id || "" : "");
  const [tools, toggle]=useState(false);
  const [days, range] = useState(7);
  const [tick, reload] = useState(0);
  const [data, show] = useState<Report | null>(null);
  const [error, fail] = useState("");
  const [query, search] = useState("");
  const [limit, more] = useState(20);
  useEffect(() => {
    const control = new AbortController();
    const signal = AbortSignal.any([
      control.signal,
      AbortSignal.timeout(20000),
    ]);
    show(null);
    fail("");
    Promise.all([
      report(session.token, team, days, signal),
      tick ? teams(session.token, signal) : Promise.resolve(null),
    ])
      .then(([value, list]) => {
        if (!control.signal.aborted) {
          show(value);
          if (list) setRows(list);
        }
      })
      .catch((e) => {
        if (!control.signal.aborted) {
          if (e instanceof Denied) exit(e.message);
          else
            fail(
              "Could not load analytics. Check the control plane and try again.",
            );
        }
      });
    return () => control.abort();
  }, [session, team, days, tick]);
  const filtered = rows.filter((r) =>
    (r.name + " " + r.id).toLowerCase().includes(query.toLowerCase().trim()),
  );
  const icons = [LayoutDashboard, Users, Server, Activity];
  return (
    <>
      <header>
        <div className="shell bar">
          {brand}
          <nav>
            {pages.map((p, i) => {
              const Icon = icons[i];
              return (
                <button
                  key={p}
                  aria-current={!tools && page === p ? "page" : undefined}
                  onClick={() => {toggle(false);open(p)}}
                >
                  <Icon size={16} />
                  {p}
                </button>
              );
            })}
            {member&&<button aria-current={tools?"page":undefined} onClick={()=>toggle(true)}>Playground</button>}
          </nav>
          <div className="account">
            <span className="local">{member?"Workspace":"Local admin"}</span>
            <Button
              variant="ghost"
              size="icon"
              title="Sign out"
              aria-label="Sign out"
              onClick={() => exit()}
            >
              <LogOut size={17} />
            </Button>
          </div>
        </div>
      </header>
      {editing !== undefined && (
        <TeamManager
          team={editing}
          token={session.token}
          close={() => manage(undefined)}
          expire={() => exit("Sign in again.")}
          save={(updated) => {
            setRows((prev) =>
              [updated, ...prev.filter((x) => x.id !== updated.id)].sort(
                (a, b) => a.name.localeCompare(b.name),
              ),
            );
            search("");
            more(20);
            reload((x) => x + 1);
          }}
        />
      )}
      {registry && (
        <PromptRegistry
          team={registry}
          token={session.token}
          close={() => setRegistry(null)}
          expire={() => exit("Sign in again.")}
        />
      )}
      {budget && (
        <BudgetRouting
          team={budget}
          token={session.token}
          expire={() => exit("Sign in again.")}
          close={() => setBudget(null)}
          save={(updated) => {
            setRows((prev) =>
              prev.map((t) => (t.id === updated.id ? updated : t)),
            );
            setBudget(updated);
            reload((x) => x + 1);
          }}
        />
      )}
      <main className="shell body">
        {member&&<div className="wslinks"><span>Per team · up to ₹5, 20,000 tokens and 30 RPM</span><a href="/refunds/" target="_blank" rel="noreferrer">Refunds ↗</a><a href="/lab/" target="_blank" rel="noreferrer">Public lab ↗</a></div>}
        {tools ? <Tools rows={rows} leave={exit}/> : page === "Traces" ? <TraceExplorer /> : <>
        <section className="headline">
          <div>
            <h1>{page === "Overview" ? "Gateway overview" : page}</h1>
            <p>
              {page === "Teams"
                ? member?"Issue a key, set limits or create a prompt. Up to three teams.":fmt(rows.length) + " registered teams"
                : page === "Overview"
                  ? "Traffic, reliability and settled usage across your gateway."
                  : "Gateway traffic and settled costs by provider."}
            </p>
          </div>
          <div className="filters">
            {page === "Teams" ? (
              <>
                <Button disabled={member&&rows.length>=3} onClick={() => manage(null)}>Create team</Button>
                <div className="entry">
                  <Search size={16} />
                  <input
                    aria-label="Search teams"
                    placeholder="Search by name or ID"
                    value={query}
                    onChange={(e) => {
                      search(e.target.value);
                      more(20);
                    }}
                  />
                </div>
              </>
            ) : (
              <>
                <div className="select">
                  <Users size={16} />
                  <select
                    aria-label="Team"
                    value={team}
                    onChange={(e) => scope(e.target.value)}
                  >
                    {!member&&<option value="">All teams</option>}
                    {rows.map((r) => (
                      <option value={r.id} key={r.id}>
                        {r.name} · {r.id.slice(0, 6)}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </div>
                <div className="select">
                  <select
                    aria-label="Period"
                    value={days}
                    onChange={(e) => range(+e.target.value)}
                  >
                    {[7, 14, 30].map((n) => (
                      <option key={n} value={n}>
                        Last {n} days
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </div>
              </>
            )}
            <Button
              variant="outline"
              size="icon"
              aria-label="Refresh"
              title="Refresh"
              onClick={() => reload((x) => x + 1)}
            >
              <RefreshCw
                size={16}
                className={!data && !error ? "animate-spin" : ""}
              />
            </Button>
          </div>
        </section>
        {error && <p role="alert">{error}</p>}
        {page === "Teams" ? (
          <section className="card scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Team",
                    "Manage",
                    "Status",
                    "Routing",
                    "RPM",
                    "Token budget",
                    "INR budget",
                  ].map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filtered.slice(0, limit).map((r) => (
                  <tr key={r.id}>
                    <td>
                      <button
                        className="link"
                        onClick={() => {
                          scope(r.id);
                          open("Overview");
                        }}
                      >
                        {r.name} <ArrowUpRight size={14} />
                      </button>
                      <small>{r.id.slice(0, 8)}</small>
                    </td>
                    <td>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => manage(r)}
                      >
                        Team &amp; keys
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        className="ml-2"
                        onClick={() => setBudget(r)}
                      >
                        Budget &amp; routing
                      </Button>
                      <Button size="sm" variant="outline" className="ml-2" onClick={() => setRegistry(r)}>
                        Prompts
                      </Button>
                    </td>
                    <td>
                      <span className={r.is_active ? "badge" : "badge off"}>
                        {r.is_active ? "Active" : "Suspended"}
                      </span>
                    </td>
                    <td>{r.routing_policy.replaceAll("_", " ")}</td>
                    <td>{fmt(r.rpm)}</td>
                    <td>{fmt(r.token_budget)}</td>
                    <td>{money(r.budget_inr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!filtered.length && <p className="empty">No teams found.</p>}
            {limit < filtered.length && (
              <Button
                className="m-4"
                variant="outline"
                onClick={() => more(limit + 20)}
              >
                Show more
              </Button>
            )}
          </section>
        ) : data ? (
          <>
            {page === "Overview" && (
              <Suspense fallback={<p className="empty">Loading charts…</p>}>
                <Overview data={data} days={days} />
              </Suspense>
            )}
            <Providers
              rows={data.providers}
              detail={page === "Providers"}
              expand={() => open("Providers")}
            />
            <small className="stamp">
              UTC calendar days · Updated{" "}
              {new Date(data.end).toLocaleTimeString()}
            </small>
          </>
        ) : (
          !error && (
            <p role="status" className="empty">
              Loading analytics…
            </p>
          )
        )}
        </>}
      </main>
    </>
  );
}
function Providers({
  rows,
  detail,
  expand,
}: {
  rows: Provider[];
  detail: boolean;
  expand: () => void;
}) {
  return (
    <section className="card">
      <div className="row tableTitle">
        <h2>Provider performance</h2>
        {!detail && (
          <button className="link" onClick={expand}>
            View details <ArrowRight size={15} />
          </button>
        )}
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                "Provider",
                "Requests",
                "Success",
                "P95 latency",
                "Tokens",
                "Spend",
                ...(detail ? ["Errors", "Fallbacks", "Cache hit rate"] : []),
              ].map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.provider ?? "-"}>
                <td>
                  <b>{r.provider || "Unassigned"}</b>
                </td>
                <td>{fmt(r.traced_requests)}</td>
                <td>{percent(r.success_rate)}</td>
                <td>
                  {r.p95_ms == null ? "—" : fmt(Math.round(r.p95_ms)) + " ms"}
                </td>
                <td>{fmt(r.used_tokens)}</td>
                <td>{money(r.spent_inr)}</td>
                {detail && (
                  <>
                    <td>{r.errors}</td>
                    <td>{r.fallbacks}</td>
                    <td>{percent(r.cache_hit_rate)}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <p className="empty">No provider activity in this period.</p>
      )}
    </section>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
