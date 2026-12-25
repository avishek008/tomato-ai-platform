import argparse
from getpass import getpass
from pathlib import Path
import sqlite3
import httpx
from .agent import run
from .ledger import ORDERS, REASONS


def main():
    parser = argparse.ArgumentParser(description="Tomato synthetic refund demonstration")
    parser.add_argument("order", choices=ORDERS)
    parser.add_argument("reason", choices=REASONS)
    parser.add_argument("--live", action="store_true", help="Use auto routing on a live gateway (metered)")
    args = parser.parse_args()
    key = getpass("Team API key: ").strip()
    if not key.startswith("tm_") or not key.isascii() or not key.isprintable():
        raise SystemExit("Use a team API key.")
    folder = Path.home()/".local"/"state"/"tomato-refund-demo"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("Synthetic orders only. No payment will be sent.")
    try:
        with httpx.Client(trust_env=False, timeout=60, follow_redirects=False) as client:
            data = run(client, key, args.order, args.reason, folder/"ledger.sqlite3",
                       live=args.live, report=lambda rid: print("Request ID",rid,flush=True))
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"Gateway returned HTTP {exc.response.status_code}") from None
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error, httpx.HTTPError):
        raise SystemExit("Check gateway mode, tool support, request traces and local ledger.") from None
    print("Tools", " → ".join(data["tools"]))
    print("Decision", data["status"], "INR", format(data["amount_paise"]/100, ".2f"))
    print("Model confirmed", data["model_confirmed"])


if __name__ == "__main__":
    main()
