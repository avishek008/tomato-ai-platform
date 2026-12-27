import { useEffect, useRef, useState } from "react";
import { X, Play } from "lucide-react";
import { Button } from "./components/ui/button";
import { Denied, get, type Team } from "./lib/api";
import { limits, rupees, topics } from "./lib/policy.mjs";
import "./budget.css";

type Balance = {
  budget_inr: string;
  spent_inr: string;
  reserved_inr: string;
  remaining_inr: string;
  token_budget: number;
  used_tokens: number;
  reserved_tokens: number;
  remaining_tokens: number;
};
type Policy = { routing_policy: string; blocked_topics: string[] };
type Preview = {
  mode: string;
  decision: string;
  redactions: number;
  providers: {
    provider: string;
    model: string;
    estimated_inr: string;
    configured_latency_ms: number;
    configured_quality: number;
  }[];
};
type Attempt = {
  id: string;
  created_at: string;
  provider: string;
  status: string;
  request_id: string;
  total_tokens: number | null;
  actual_inr: string | null;
};
type History = { items: Attempt[]; next_cursor: string | null };
type Props = {
  team: Team;
  token: string;
  close: () => void;
  save: (t: Team) => void;
  expire: () => void;
};
const fmt = (n: number) => n.toLocaleString("en-IN");
class Notice extends Error {}
export default function BudgetRouting({
  team,
  token,
  close,
  save,
  expire,
}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [tab, open] = useState("Budget");
  const [balance, setBalance] = useState<Balance>();
  const [policy, setPolicy] = useState<Policy>();
  const [amount, setAmount] = useState("");
  const [count, setCount] = useState("");
  const [route, setRoute] = useState("");
  const [rules, setRules] = useState("");
  const [text, setText] = useState("Where is my order?");
  const [model, setModel] = useState("auto");
  const [maximum, setMaximum] = useState("512");
  const [preview, setPreview] = useState<Preview>();
  const [history, setHistory] = useState<History>();
  const [error, fail] = useState("");
  const [note, notify] = useState("");
  const [busy, wait] = useState(false);
  const [failedLoads, setFailedLoads] = useState<string[]>([]);
  const [revision, refresh] = useState(0);
  const base = "teams/" + team.id;
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  useEffect(() => {
    setFailedLoads([]);
    const c = new AbortController();
    const signal = AbortSignal.any([c.signal, AbortSignal.timeout(15000)]);
    const read = <T,>(path: string, fn: (v: T) => void) =>
      get<T>(token, base + path, signal)
        .then((v) => {
          if (!c.signal.aborted) fn(v);
        })
        .catch((e) => {
          if (!c.signal.aborted) {
            if (e instanceof Denied) expire();
            else
              setFailedLoads((old) => [
                ...old,
                path === "/budget"
                  ? "Budget"
                  : path === "/policy"
                    ? "Routing"
                    : "History",
              ]);
          }
        });
    void read<Balance>("/budget", (b) => {
      setBalance(b);
      setAmount(b.budget_inr);
      setCount(String(b.token_budget));
    });
    if (!policy)
      void read<Policy>("/policy", (p) => {
        setPolicy(p);
        setRoute(p.routing_policy);
        setRules(p.blocked_topics.join("\n"));
      });
    void read<History>("/budget/reservations?limit=10", setHistory);
    return () => c.abort();
  }, [revision]);
  async function action(kind: string) {
    wait(true);
    fail("");
    notify("");
    try {
      if (kind === "more" && history?.next_cursor) {
        const next = await get<History>(
          token,
          base +
            "/budget/reservations?limit=10&cursor=" +
            encodeURIComponent(history.next_cursor),
          AbortSignal.timeout(15000),
        );
        setHistory({ ...next, items: [...history.items, ...next.items] });
        return;
      }
      const dry = kind === "preview";
      let patch: Record<string, unknown> = {};
      try {
        if (kind === "budget" && balance)
          patch = { ...limits(amount, count, balance) };
        else if (policy) {
          const list = topics(rules);
          if (dry || route !== policy.routing_policy)
            patch.routing_policy = route;
          if (
            dry ||
            JSON.stringify(list) !== JSON.stringify(policy.blocked_topics)
          )
            patch.blocked_topics = list;
          if (dry) {
            setPreview(undefined);
            if (
              !text.trim() ||
              !model.trim() ||
              !/^\d+$/.test(maximum) ||
              +maximum < 1 ||
              +maximum > 2147483647
            )
              throw new Error(
                "Enter a message, model and positive output limit.",
              );
            Object.assign(patch, {
              text,
              model: model.trim(),
              max_tokens: Number(maximum),
            });
          }
        }
      } catch (e) {
        throw new Notice((e as Error).message);
      }
      if (!Object.keys(patch).length) {
        notify("No changes to save.");
        return;
      }
      const res = await fetch(
        (token==="workspace"?"/workspace/":"/api/admin/") + base + (dry ? "/policy/preview" : ""),
        {
          method: dry ? "POST" : "PATCH",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
          },
          cache: "no-store",
          redirect: "error",
          signal: AbortSignal.timeout(20000),
          body: JSON.stringify(patch),
        },
      );
      if (res.status === 401) throw new Denied();
      if (res.status === 409)
        throw new Notice(
          "The team is busy or usage has changed. Reopen to check the latest limits.",
        );
      if (res.status === 422)
        throw new Notice("Check the values and topic list.");
      if (!res.ok) throw new Error();
      if (dry) {
        setPreview(await res.json());
        return;
      }
      const updated: Team & Policy = await res.json();
      save(updated);
      if (kind === "budget") {
        setBalance(undefined);
        setHistory(undefined);
        refresh((n) => n + 1);
      } else {
        setPolicy(updated);
        setRoute(updated.routing_policy);
        setRules(updated.blocked_topics.join("\n"));
        setPreview(undefined);
      }
      notify(kind === "budget" ? "Budget saved." : "Policy saved.");
    } catch (e) {
      if (e instanceof Denied) expire();
      else
        fail(
          e instanceof Notice
            ? e.message
            : kind === "preview"
              ? "Preview unavailable."
              : kind === "more"
                ? "Could not load history."
                : "Update unconfirmed. Reopen before retrying.",
        );
    } finally {
      wait(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      className="manager budgets"
      aria-labelledby="policy-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="row">
        <h2 id="policy-title">Budget &amp; routing</h2>
        <Button
          variant="ghost"
          size="icon"
          disabled={busy}
          aria-label="Close"
          onClick={close}
        >
          <X size={18} />
        </Button>
      </div>
      <strong>{team.name}</strong>
      <small>{team.id}</small>
      <div className="panels">
        {["Budget", "Routing", "History"].map((t) => (
          <Button
            key={t}
            disabled={busy}
            size="sm"
            aria-pressed={t === tab}
            variant={t === tab ? "default" : "ghost"}
            onClick={() => {
              open(t);
              fail("");
              notify("");
            }}
          >
            {t}
          </Button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {note && <p role="status">{note}</p>}
      <fieldset
        disabled={busy}
        onChange={() => {
          notify("");
          fail("");
          setPreview(undefined);
        }}
      >
        {tab === "Budget" && balance && (
          <>
            <div className="balances">
              {[
                ["Spent", rupees(balance.spent_inr)],
                ["Reserved", rupees(balance.reserved_inr)],
                ["Remaining", rupees(balance.remaining_inr)],
                ["Used tokens", fmt(balance.used_tokens)],
                ["Held tokens", fmt(balance.reserved_tokens)],
                ["Tokens left", fmt(balance.remaining_tokens)],
              ].map(([label, value]) => (
                <div key={label}>
                  <small>{label}</small>
                  <strong>{value}</strong>
                </div>
              ))}
            </div>
            <div className="pair">
              <label>
                INR limit
                <input
                  inputMode="decimal"
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                />
              </label>
              <label>
                Token limit
                <input
                  inputMode="numeric"
                  value={count}
                  onChange={(e) => setCount(e.target.value)}
                />
              </label>
            </div>
            <p>Limits include settled usage and outstanding reservations.</p>
            <Button onClick={() => action("budget")}>Save budget</Button>
          </>
        )}
        {tab === "Routing" && policy && (
          <>
            <label>
              Routing policy
              <select value={route} onChange={(e) => setRoute(e.target.value)}>
                <option value="cheapest">Cheapest</option>
                <option value="fastest">Fastest</option>
                <option value="best_quality">Best quality</option>
              </select>
            </label>
            <label>
              Blocked topics · one per line
              <textarea
                rows={2}
                value={rules}
                onChange={(e) => setRules(e.target.value)}
              />
            </label>
            <Button onClick={() => action("policy")}>Save policy</Button>
            <div className="trial">
              <h3>Preview draft</h3>
              <small>
                Uses the control plane configuration. No inference or charge.
              </small>
              <label>
                Sample message
                <textarea
                  rows={2}
                  maxLength={4096}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              </label>
              <div className="pair">
                <label>
                  Model
                  <input
                    maxLength={200}
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                  />
                </label>
                <label>
                  Max output tokens
                  <input
                    inputMode="numeric"
                    value={maximum}
                    onChange={(e) => setMaximum(e.target.value)}
                  />
                </label>
              </div>
              <Button variant="outline" onClick={() => action("preview")}>
                <Play size={14} />
                Preview route
              </Button>
              {preview && (
                <div className="preview" role="status">
                  <b>
                    {preview.decision.replaceAll("_", " ")} · {preview.mode}
                  </b>
                  <small>Redactions {preview.redactions}</small>
                  {preview.providers.map((p, i) => (
                    <div key={p.provider}>
                      <b>
                        {i + 1}. {p.provider}
                      </b>{" "}
                      · {p.model}
                      <small>
                        Estimated {rupees(p.estimated_inr)} · Configured{" "}
                        {p.configured_latency_ms} ms · Quality{" "}
                        {p.configured_quality}
                      </small>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
        {tab === "History" && history && (
          <>
            <h3>Provider attempts</h3>
            {!history.items.length && <p>No reservations for this team yet.</p>}
            {history.items.map((a) => (
              <div className="key" key={a.id}>
                <div className="row">
                  <b>{a.provider}</b>
                  <span>{a.status.replaceAll("_", " ")}</span>
                </div>
                <small>
                  {new Date(a.created_at).toLocaleString()} ·{" "}
                  {a.total_tokens === null ? "—" : fmt(a.total_tokens)} tokens ·{" "}
                  {a.actual_inr === null ? "—" : rupees(a.actual_inr)}
                </small>
                <small>Request {a.request_id}</small>
              </div>
            ))}
            {history.next_cursor && (
              <Button
                className="mt-3"
                variant="outline"
                onClick={() => action("more")}
              >
                Show more
              </Button>
            )}
          </>
        )}
        {((tab === "Budget" && !balance) ||
          (tab === "Routing" && !policy) ||
          (tab === "History" && !history)) && (
          <p>
            {failedLoads.includes(tab)
              ? "Unavailable. Close and reopen to retry."
              : "Loading…"}
          </p>
        )}
      </fieldset>
    </dialog>
  );
}
