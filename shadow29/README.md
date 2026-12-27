# Shadow traffic

This opt-in Python client mirrors a sample of successful text requests through the gateway. Applications must call ShadowClient.chat. Ordinary gateway traffic and the public Playground remain unchanged.

## Try two synthetic cases

Run `python -m unittest shadow29.test_client` from the repository root in the backend virtual environment. The tests make no external calls.

For a live demonstration run `python -m shadow29.demo`. Supply two different disposable team keys at the hidden prompts, both under your control. Set limits on both teams first and allow the same topics. The demo makes up to four billable chat requests plus trace reads. Revoke both keys afterward. It prints an aggregate comparison without prompts or answers.

## Integration

Construct ShadowClient with separate HTTP clients pointed at the trusted gateway, separate primary and candidate team keys, and a sampling percentage from 0 to 100. Set finite client timeouts and disable redirects. Use only synthetic or specifically authorized data. Different keys alone do not guarantee separate teams.

Sampling defaults to zero. The default candidate cap is two jobs per client instance, with four queue slots and one worker. The server enforces the separate team's token and INR limits. Shared upstream quotas and infrastructure still apply. Call close after producers stop to drain the queue and collect the report. The demo drains after each case so both settlements are available.

The client redacts text before sending it to either team. A successful primary response with a complete answer can enqueue a copy without waiting for the candidate. The client only sends one plain text message. It never forwards tools or executes model actions. A full queue drops work. A worker failure leaves the primary response intact. Jobs and reports are in memory and can be lost on process exit. Only sanitized metrics are exported. The response digest is used in memory to compare trimmed text.

The candidate runs under its own policy. Both model assignments must match the settled trace routes. Fallback, missing accounting, cache hits and incomplete answers are excluded from agreement. The comparison uses total client latency per chat call. Agreement is separate from the ground-truth evaluation in docs/submission/LIVE_EVALUATION.md.
