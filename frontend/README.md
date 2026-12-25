# Tomato AI console

Local admin dashboard with team, key, budget, prompt and evaluation management. Use Node 20.20.2 and npm 10.8.2 or a compatible toolchain.

1. Run the FastAPI control plane on 127.0.0.1 port 8001 with TOMATO_ADMIN_TOKEN set to a 64-character lowercase hex secret in the backend process. Never put that secret in a VITE_ variable.
2. In frontend run `npm ci`, `npm test`, `npm run build`, then `npm run dev`.
3. Open http://127.0.0.1:5173 and enter the token. It is held in React state. Reload or sign out to clear the session.

The development server proxies /api/admin/ to the control plane and /v1/traces to the gateway on port 8000. A deployed build requires an equivalent same-origin reverse proxy. Keep development servers on loopback.

Overview and Providers use the same UTC reporting window, including the current partial day. Requests and success rates use trace records, while INR and token usage use settled reservations. Mock activity can contribute simulated costs. Team rows display configured limits. Selecting a team opens the filtered overview.

The UI uses React, TypeScript, Tailwind, a local shadcn-compatible button and configuration, Lucide icons, and a lazy-loaded Recharts overview.
