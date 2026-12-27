"""Run only with disposable teams and spending limits."""
import json
import time


def demo(factory, primary, candidate, keys):
    results = []
    for days in (7, 9):
        if results:
            time.sleep(10)
        client = factory(primary, candidate, *keys, sample=100, limit=1)
        try:
            response = client.chat(f"A refund is eligible up to and including 7 days. Delivery was {days} days ago. Reply only APPROVE or DECLINE.")
            print("Primary HTTP", response.status_code, "for day", days, flush=True)
            status = response.status_code
        finally:
            report = client.close()
        row = report["pairs"][0] if report["pairs"] else {"agreement":"not mirrored"}
        row.update(days=days, primary_status=status)
        results.append(row)
    return results


if __name__ == "__main__":
    import getpass
    import httpx
    from .client import ShadowClient
    keys = [getpass.getpass("Dedicated " + role + " team key: ").strip()
            for role in ("primary", "candidate")]
    options = dict(base_url="https://16.179.255.152", timeout=90, trust_env=False)
    with httpx.Client(**options) as primary, httpx.Client(**options) as candidate:
        print(json.dumps(demo(ShadowClient, primary, candidate, keys), indent=2))
