import { useEffect, useRef, useState } from "react";
import {
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  Plus,
  ShieldCheck,
  X,
} from "lucide-react";
import { Button } from "./components/ui/button";
import { Denied, get, type Team } from "./lib/api";
import { keyMetadata, keyPath, teamChange } from "./lib/team-actions.mjs";
import "./teams.css";

type Key = {
  id: string;
  name: string;
  key_prefix: string;
  is_active: boolean;
  team_id: string;
  created_at: string;
  last_used_at: string | null;
};
type Action =
  | "edit"
  | "issue"
  | "rename"
  | "rotate"
  | "revoke"
  | "suspend"
  | "activate"
  | "secret"
  | "list";
type Issued = { key: Key; api_key: string };
type Props = {
  team: Team | null;
  token: string;
  close: () => void;
  save: (team: Team) => void;
  expire: () => void;
};

export default function TeamManager({
  team,
  token,
  close,
  save,
  expire,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [action, setAction] = useState<Action>(team ? "list" : "edit");
  const [key, pick] = useState<Key | null>(null);
  const [keys, setKeys] = useState<Key[]>([]);
  const [secret, setSecret] = useState("");
  const [visible, reveal] = useState(false);
  const [message, notify] = useState("");
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [loading, load] = useState(false);
  const [refresh, refreshKeys] = useState(0);
  const [local, setLocal] = useState(team);
  const base = local ? "teams/" + local.id : "teams";
  const titles = {
    edit: local ? "Edit team" : "Create team",
    list: "Team settings",
    issue: "Issue API key",
    rename: "Rename key",
    rotate: "Rotate key",
    revoke: "Revoke key",
    suspend: "Suspend team",
    activate: "Activate team",
    secret: "Save your API key",
  };
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  useEffect(() => {
    if (!local || action !== "list") return;
    const controller = new AbortController();
    async function read() {
      load(true);
      setKeys([]);
      try {
        const list: Key[] = [];
        let cursor: string | null = null;
        const seen = new Set<string>();
        do {
          const page: { items: Key[]; next_cursor: string | null } = await get(
            token,
            base +
              "/keys?limit=100" +
              (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
            AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
          );
          list.push(...page.items.map((k) => keyMetadata(k, local!.id)));
          cursor = page.next_cursor;
          if (cursor && seen.has(cursor)) throw new Error();
          if (cursor) seen.add(cursor);
        } while (cursor);
        if (!controller.signal.aborted)
          setKeys(
            list.sort(
              (a, b) =>
                Number(b.is_active) - Number(a.is_active) ||
                b.created_at.localeCompare(a.created_at),
            ),
          );
      } catch (e) {
        if (!controller.signal.aborted) {
          if (e instanceof Denied) expire();
          else fail("Unable to load API keys. Retry from this panel.");
        }
      } finally {
        if (!controller.signal.aborted) load(false);
      }
    }
    void read();
    return () => controller.abort();
  }, [local, action, refresh]);
  function go(next: Action, target: Key | null = null) {
    fail("");
    notify("");
    setSecret("");
    reveal(false);
    pick(target);
    setAction(next);
    if (next === "list") setKeys([]);
  }
  async function write<T>(
    path: string,
    method: string,
    body?: object,
  ): Promise<T> {
    const res = await fetch((token==="workspace"?"/workspace/":"/api/admin/") + path, {
      method,
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(20000),
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 401) throw new Denied();
    if (!res.ok) throw new Error(String(res.status));
    return res.json();
  }
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = new FormData(e.currentTarget);
    const name = String(form.get("name") ?? "").trim();
    wait(true);
    fail("");
    try {
      if (action === "edit" || action === "suspend" || action === "activate") {
        const data =
          action === "edit"
            ? teamChange(name, String(form.get("rpm")))
            : undefined;
        const updated = await write<Team>(
          action === "edit" ? base : base + "/" + action,
          action === "edit" && local ? "PATCH" : "POST",
          data,
        );
        setLocal(updated);
        save(updated);
        go("list");
        notify("Team saved.");
      } else if (local) {
        const path = key ? keyPath(local.id, key.id, action) : base + "/keys";
        if (action === "rotate" || action === "issue") {
          const result = await write<Issued>(
            path,
            "POST",
            action === "issue" ? { name } : undefined,
          );
          go("secret");
          setSecret(result.api_key);
        } else {
          await write(
            path,
            action === "rename" ? "PATCH" : "POST",
            action === "rename" ? { name } : undefined,
          );
          go("list");
          notify(action === "revoke" ? "Key revoked." : "Key renamed.");
        }
      }
    } catch (e) {
      if (e instanceof Denied) {
        expire();
        return;
      }
      const status = e instanceof Error ? e.message : "";
      fail(
        status === "422" || status.startsWith("Enter ")
          ? "Check the name and any limits."
          : status === "409"
            ? "This resource changed or is busy. Reopen the team before retrying."
            : "Change unconfirmed. Check the team and keys before retrying.",
      );
    } finally {
      wait(false);
    }
  }
  const danger = ["revoke", "rotate", "suspend"].includes(action);
  const named = ["issue", "rename", "edit"].includes(action);
  return (
    <dialog
      ref={ref}
      className="manager"
      aria-labelledby="manager-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy && action !== "secret") close();
      }}
    >
      <div className="row">
        <h2 id="manager-title">{titles[action]}</h2>
        {action !== "secret" && (
          <Button
            variant="ghost"
            size="icon"
            disabled={busy}
            aria-label="Close"
            onClick={close}
          >
            <X size={18} />
          </Button>
        )}
      </div>
      {local && (
        <div className="identity">
          <div>
            <strong>{local.name}</strong>
            <small>{local.id}</small>
          </div>
          <span className={local.is_active ? "badge" : "badge off"}>
            {local.is_active ? "Active" : "Suspended"}
          </span>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {action === "list" && local ? (
        <>
          <div className="actions">
            <Button size="sm" variant="outline" onClick={() => go("edit")}>
              Edit team
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => go(local.is_active ? "suspend" : "activate")}
            >
              {local.is_active ? "Suspend" : "Activate"}
            </Button>
          </div>
          <div className="row key-title">
            <h3>
              <KeyRound size={16} /> API keys
            </h3>
            <Button
              size="sm"
              disabled={!local.is_active || loading}
              onClick={() => go("issue")}
            >
              <Plus size={15} /> Issue key
            </Button>
          </div>
          {loading ? (
            <p>Loading keys…</p>
          ) : error ? (
            <Button
              variant="outline"
              onClick={() => {
                fail("");
                refreshKeys((n) => n + 1);
              }}
            >
              Retry
            </Button>
          ) : !keys.length ? (
            <p>No API keys issued yet.</p>
          ) : (
            keys.map((k) => (
              <div key={k.id} className="key">
                <div className="row">
                  <strong>{k.name}</strong>
                  <span className={k.is_active ? "badge" : "badge off"}>
                    {k.is_active ? "Active" : "Revoked"}
                  </span>
                </div>
                <small>
                  {k.key_prefix}… · Created{" "}
                  {new Date(k.created_at).toLocaleDateString()}
                </small>
                {k.is_active && (
                  <div className="actions">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => go("rename", k)}
                    >
                      Rename
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!local.is_active}
                      onClick={() => go("rotate", k)}
                    >
                      Rotate
                    </Button>
                    <Button
                      variant="ghost"
                      className="text-red-700"
                      size="sm"
                      onClick={() => go("revoke", k)}
                    >
                      Revoke
                    </Button>
                  </div>
                )}
              </div>
            ))
          )}
        </>
      ) : action === "secret" ? (
        <>
          <p>
            This is the only time the full key is available. Store it privately
            before leaving this screen.
          </p>
          <div className="entry">
            <input
              aria-label="New API key"
              type={visible ? "text" : "password"}
              autoComplete="off"
              readOnly
              value={secret}
              onFocus={(e) => e.target.select()}
            />
            <Button
              variant="ghost"
              size="icon"
              aria-label={visible ? "Hide key" : "Show key"}
              onClick={() => reveal(!visible)}
            >
              {visible ? <EyeOff size={17} /> : <Eye size={17} />}
            </Button>
          </div>
          <div className="actions">
            <Button
              variant="outline"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(secret);
                  notify("Key copied.");
                } catch {
                  notify("Select and copy the key manually.");
                }
              }}
            >
              <Copy size={16} />
              Copy key
            </Button>
            <Button onClick={() => go("list")}>
              <ShieldCheck size={16} />
              Done
            </Button>
          </div>
        </>
      ) : (
        <form key={action} onSubmit={submit}>
          {key && (
            <p>
              <b>{key.name}</b> · {key.key_prefix}…
            </p>
          )}
          {named && (
            <label>
              {action === "edit" ? "Team name" : "Key name"}
              <input
                name="name"
                required
                pattern=".*\S.*"
                maxLength={action === "edit" ? 150 : 100}
                defaultValue={action === "edit" ? local?.name : key?.name}
                autoComplete="off"
              />
            </label>
          )}
          {action === "edit" && (
            <label>
              Requests per minute
              <input
                name="rpm"
                type="number"
                min="0"
                max="2147483647"
                step="1"
                required
                defaultValue={local?.rpm ?? (token==="workspace"?15:60)}
              />
            </label>
          )}
          {!local && (
            <p>
              New teams start with {token==="workspace"?"₹2 and 10,000 tokens":"₹1,000 and 1,000,000 tokens"}. No key is
              created automatically.
            </p>
          )}
          {action === "rotate" && (
            <p>
              Rotation immediately revokes the old key. Clients using it will
              need the new key.
            </p>
          )}
          {action === "revoke" && (
            <p>
              This key will stop working immediately. Revocation is permanent.
            </p>
          )}
          {action === "suspend" && (
            <p>
              Suspension blocks new gateway requests for every key on this team.
            </p>
          )}
          {action === "activate" && (
            <p>Existing active keys will work again.</p>
          )}
          <div className="actions">
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => (local ? go("list") : close())}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={busy}
              className={danger ? "bg-red-700 hover:bg-red-800" : ""}
            >
              {busy
                ? "Saving…"
                : action === "edit" && local
                  ? "Save changes"
                  : titles[action]}
            </Button>
          </div>
        </form>
      )}
    </dialog>
  );
}
