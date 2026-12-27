# User workspaces

The account service runs separately from the gateway. The production site needs a reverse proxy for /workspace/ before switching the static frontend. Keep the administrator console at /#admin. Email is a login identifier only. There is no email verification, recovery mail, shared membership or invitation flow. Users can change their password while signed in.

The broker stores salted scrypt hashes and hashed opaque session IDs in a local SQLite database. Sessions use Secure, HttpOnly, SameSite=Strict cookies scoped to /workspace/ with a 24-hour lifetime. One account owns up to three teams. The broker accepts a fixed list of team endpoints and validates ownership before sending requests to loopback control and lab APIs. Analytics always require a team. Live chat and traces use the existing per-team bearer key. A key remains valid across logout until revoked or the team is suspended. Never submit personal data or reuse a real password for this demo.

Demo limits include 40 registrations per UTC day, 400 total, 3 teams per account, 30 RPM per key, 20,000 tokens and INR 5 per team. Provider availability and existing global limits still apply. These limits do not guarantee a provider bill ceiling. Monitor account volume, usage and unsettled reservations. There is no automatic account deletion. Single host, single broker worker. Back up the workspace database together with control-plane data.

Use Teams to issue a key and manage budget and routing. Create versions with the same variables, preview and activate them. Evaluations run via the existing mock worker with a temporary team key, up to eight planned calls and 512 output tokens per case. One job runs at a time. Refresh history to check its status. A crash can interrupt cleanup, so inspect worker keys and jobs after restarts.

Playground accepts a team API key for real requests. Select the matching team for experiments. Create a split and send different opaque cohort IDs to exercise assignment. Streaming is available for standard chat. Traces accepts the same key. Refunds remain simulated. The separate operator MCP tools retain their existing permissions.

For team MCP access generate a report key in Playground. Use the Python environment installed by phase19/check-mcp.sh and launch workspace20/reports.py via stdio with TOMATO_WORKSPACE_KEY in your client's secret store. Four tools cover team usage, provider performance, experiment listing and individual reports. Only one report key per account is active. Rotating, revoking or changing the password invalidates the old key. Report keys expire in 24 hours.

Run python -B -m workspace20.tests from the project root for offline tests. The private integration script is for the EC2 host only. It creates persistent synthetic rows and runs mock inference. Its account database is temporary. ChatGPT assisted with implementation and test preparation.
