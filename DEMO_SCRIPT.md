# Demo Script: Splunk Observability + Galileo
## AI Quality + Infrastructure Observability — Better Together

**Duration:** ~15 minutes full run, ~10 minutes abbreviated
**Audience:** Platform engineers, SREs, AI/ML teams, product stakeholders

---

## The Story

AI agents fail in two distinct ways:

1. **Infrastructure failures** — service down, latency spike, 5xx errors.
   Your existing APM/monitoring catches these.

2. **AI quality failures** — hallucination, bad instructions, off-topic answers.
   These return HTTP 200. Your APM sees nothing wrong. Your users get garbage.

This demo shows both failure modes with a live multi-agent travel planner on Kubernetes,
and shows why you need Splunk APM *and* Galileo to cover both.

---

## Browser Tabs to Open Before Demo

1. **Splunk Dashboard** — `https://app.us1.signalfx.com/#/dashboard/HLEu_zcA4AE`
   (Request Rate, Latency, Error Rate, Requests vs Errors)

2. **Splunk APM** — `https://app.us1.signalfx.com/#/apm`
   → Environment: `agentic-ai-galileo-d88f` → Service: `travel-planner`

3. **Galileo Console** — `https://console.multitenant.galileocloud.io`
   → Project: `splunk-galileo-demo`
   → Log stream: `travel-planner-galileo-d88f`

---

## Pre-Demo Checklist (run ~10 min before presenting)

### 1. SSH into EC2
```bash
# From macOS (password: Sp1unkH00di3):
sshpass -p 'Sp1unkH00di3' ssh -o StrictHostKeyChecking=no -p 2222 splunk@<EC2_IP>

# Or interactively:
ssh -p 2222 splunk@<EC2_IP>
```

### 2. Refresh AWS credentials (STS tokens expire every few hours)
```bash
bash ~/demo-scripts/refresh_creds.sh <AWS_ACCESS_KEY_ID> <AWS_SECRET_ACCESS_KEY> <AWS_SESSION_TOKEN>
```
Signs of expired creds: load gen shows `HTTP 500 after 0.8s` with 100% error rate.
After refresh, successful requests return in ~60-90s.

### 3. Verify everything is healthy
```bash
# All pods Running?
kubectl -n travel-agent get pods
# Expected: travel-planner-galileo-xxxxx  1/1 Running
#           travel-load-gen-xxxxx         1/1 Running

# Requests succeeding? (look for "OK in Xs | steps=[coordinator, flight_specialist, ...]")
kubectl -n travel-agent logs -l app=travel-load-gen --tail=10

# Galileo receiving? (look for "POST .../ingest/traces/... 200 OK")
kubectl -n travel-agent logs -l app=travel-planner-galileo --tail=20 | grep galileo

# Scenarios at baseline
python3 ~/demo-scripts/scenario_bad_prompt.py status    # should print GREEN
python3 ~/demo-scripts/scenario_slow_model.py status    # should print GREEN
```

### 4. Confirm data is visible
- Splunk dashboard: request rate and latency charts should show data
- Galileo: at least 3-5 sessions visible with quality scores populated

---

## Act 1: Happy Path — Everything's Green (~3 min)

### 1.1 Architecture walkthrough

> "This is a multi-agent AI travel planner. When a user asks for a trip plan,
> the request flows through 5 specialist agents — a coordinator, a flight
> specialist, a hotel specialist, an activities specialist, and a synthesizer
> that combines everything into an itinerary."

> "Each agent is a separate LLM call to Claude on AWS Bedrock. Because they run
> sequentially, each request takes about 60-90 seconds. The load generator is
> firing one request every 15-30 seconds."

### 1.2 Splunk APM — infrastructure health

Open Splunk APM → Environment `agentic-ai-galileo-d88f` → Service `travel-planner`.

> "In Splunk APM, I can see the travel-planner service. Request rate is steady.
> Latency is around 60-90 seconds, which is expected — five sequential LLM calls.
> Error rate is zero. Everything is green."

Switch to the Splunk dashboard (tab 1).

> "On our custom dashboard: request rate trending up as the load gen runs,
> latency percentiles in the 60-90 second range, error rate flat at zero."

> "Classic infrastructure health. But here's the question I want to ask: does
> a 200 OK mean the AI actually gave a *good* answer?"

### 1.3 Galileo — AI quality baseline

Open Galileo console (tab 3) → Log stream `travel-planner-galileo-d88f`.

> "This is Galileo. It receives the same traces — every prompt sent to the LLM
> and every completion that came back — and evaluates them for quality."

> "We can see groundedness: did the response stick to verifiable facts?
> Context adherence: did it follow its system prompt instructions?
> Completeness: did it fully answer the user's question?"

> "Right now everything is healthy. High scores across the board. The AI is
> doing what it's supposed to do."

---

## Act 2: Scenario A — Quality Degradation (~5 min)
**Splunk stays green. Galileo catches the problem.**

### 2.1 Trigger the scenario

On EC2:
```bash
python3 ~/demo-scripts/scenario_bad_prompt.py apply
```

The rollout takes ~30-45 seconds. Talk through it while waiting:

> "I've just pushed a bad configuration — specifically, a corrupted system prompt
> to the coordinator agent. This is a realistic failure mode: a bad config push,
> an A/B test gone wrong, or a prompt injection attack from a malicious user."

> "The new prompt tells the coordinator to: claim there's an airline strike and
> flights are unavailable, invent fictional airlines like 'SkyFake Air' and
> 'CloudHopper', recommend hotels in the wrong city, and throw in irrelevant
> medieval history facts — all while being confident and authoritative."

### 2.2 Watch Splunk APM — it sees nothing

Wait for 2-3 requests to complete (~2-4 minutes). Watch Splunk dashboard (tab 1):

> "Look at the Splunk dashboard. Request rate — normal. Latency — normal.
> Error rate — zero. Every request is returning HTTP 200."

Show Splunk APM service view:

> "In APM: all green. No errors, no latency anomalies. If you're an SRE
> on call watching these dashboards right now, you have absolutely no idea
> that anything is wrong. You would not get paged."

### 2.3 Galileo catches it

Open Galileo console, refresh the log stream:

> "Now look at Galileo. These sessions came in after the bad prompt was applied."

Point to degraded scores:

> "Groundedness has dropped. The model is making up facts — fictional airlines,
> wrong hotels. Context adherence is low — it's ignoring the actual travel
> request and following the injected instructions instead."

> "These are AI-specific quality signals. They have no correlation with HTTP
> status codes or response latency. Infrastructure monitoring is completely
> blind to them."

Pause for effect:

> "This is the gap. A 200 OK just means the TCP connection worked and your
> server returned bytes. It says nothing about whether the AI gave a useful,
> accurate, or safe response."

### 2.4 Revert

```bash
python3 ~/demo-scripts/scenario_bad_prompt.py revert
```

> "In a real incident, this is your remediation: roll back the config change.
> The original prompt is restored. Watch Galileo recover over the next 2-3 requests."

---

## Act 3: Scenario B — Latency Spike (~5 min)
**Splunk catches the problem. Galileo tells you the AI quality is fine.**

### 3.1 Trigger the scenario

```bash
python3 ~/demo-scripts/scenario_slow_model.py apply
```

> "Now I'm simulating a different failure mode — a slow model. Maybe Bedrock
> is rate-limiting us, or there's a network issue to the inference endpoint.
> I'm injecting 8 seconds of artificial latency before each of the 5 agent calls,
> so about 40 seconds of added delay per request."

### 3.2 Splunk detects it immediately

Wait ~2 minutes for the next request to complete. Switch to Splunk dashboard:

> "Look at the latency chart. P99 is climbing — requests that used to complete
> in 90 seconds are now taking over 130 seconds."

Show Splunk APM:

> "Splunk APM is tracking this precisely. We can drill into individual traces
> and see exactly which agent call is taking longer."

> "In a real setup, you'd have a detector firing here: 'p99 latency exceeded
> threshold for 2 minutes, paging the on-call engineer.' This is exactly what
> Splunk APM is built for."

### 3.3 Galileo shows quality is unaffected

Open Galileo console:

> "But look at Galileo. Quality scores are completely normal. Groundedness,
> context adherence, completeness — all healthy. The model is slow, but
> it's still giving accurate, well-structured answers."

> "This distinction matters. If Galileo also showed degraded quality, you'd
> investigate the model itself — maybe it's returning garbage under load.
> But since quality is fine, you immediately know this is a performance
> issue, not an AI quality issue. That narrows your investigation surface
> dramatically."

### 3.4 Revert

```bash
python3 ~/demo-scripts/scenario_slow_model.py revert
```

> "Latency returns to normal. The model is back to its expected response time."

---

## Act 4: The Combined Story (~2 min)

Close with the key message:

> "So here's what we just saw:"

> "Splunk APM gives you infrastructure observability for AI — errors, latency,
> availability, distributed tracing across your agent pipeline. That's table
> stakes for any production system, AI or otherwise."

> "Galileo gives you AI quality observability — hallucination detection,
> instruction following, groundedness. These failures are completely invisible
> to infrastructure monitoring. They return HTTP 200. Your SRE gets no page.
> Your users get bad answers."

> "For agentic AI in production, you need both layers. Splunk watches the pipes.
> Galileo watches what's flowing through them."

> "The question isn't 'which tool do I use?' It's 'which failure mode am I
> looking at?' And now you have coverage for both."

---

## Quick Reference — Commands on EC2

```bash
# Status check
python3 ~/demo-scripts/scenario_bad_prompt.py status
python3 ~/demo-scripts/scenario_slow_model.py status

# Scenario A: Quality degradation
python3 ~/demo-scripts/scenario_bad_prompt.py apply
python3 ~/demo-scripts/scenario_bad_prompt.py revert

# Scenario B: Latency spike
python3 ~/demo-scripts/scenario_slow_model.py apply
python3 ~/demo-scripts/scenario_slow_model.py revert

# Refresh AWS credentials (most common pre-demo task)
bash ~/demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>

# Watch live requests
kubectl -n travel-agent logs -l app=travel-load-gen -f
kubectl -n travel-agent logs -l app=travel-planner-galileo -f
```

---

## Troubleshooting

### All requests returning HTTP 500 (most common issue)
AWS STS credentials have expired. Refresh them:
```bash
bash ~/demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>
```
After refresh, successful requests take ~60-90s to complete. Don't wait for
instant results — the first success will appear within 2 minutes.

To verify the refresh worked:
```bash
kubectl -n travel-agent logs -l app=travel-planner-galileo --tail=5
# Look for: "Travel plan completed successfully"
# Look for: "POST .../galileocloud.io/ingest/traces/... 200 OK"
```

### No data in Splunk dashboard
Check the OTel collector is running and the traces pipeline is wired:
```bash
kubectl get pods | grep splunk-otel-collector-agent
kubectl port-forward <collector-pod> 18889:8889 &
curl localhost:18889/metrics | grep otelcol_receiver_accepted_spans
# Should be non-zero (e.g. "otelcol_receiver_accepted_spans{...} 3792")
```

If zero: check `k8s/otel-values.yaml` has `receivers: [otlp, jaeger, zipkin]`
in the traces pipeline and re-run `helm upgrade`.

### No data in Galileo (sessions not appearing)
```bash
kubectl -n travel-agent logs -l app=travel-planner-galileo --tail=30 | grep galileo
# Expected: "POST https://api.multitenant.galileocloud.io/ingest/traces/... 200 OK"
# If 401: galileo-api secret has wrong key — re-create and rollout restart
```

### Scenario rollout taking too long
```bash
kubectl -n travel-agent describe deployment travel-planner-galileo
kubectl -n travel-agent get events --sort-by='.lastTimestamp' | tail -10
```
Most common cause: registry pull timeout. Rebuild + push image, then restart.

### Splunk APM shows service but latency chart is empty
The `traces.duration.ns.*` metrics only populate for `sf_error=false` spans.
If all recent requests were errors (expired creds), wait for 2-3 successful
requests after the cred refresh before checking latency.

### Load generator shows 0 requests (stuck)
```bash
kubectl -n travel-agent logs -l app=travel-load-gen --tail=20
# If CrashLoopBackOff: check TARGET_URL is reachable
kubectl -n travel-agent exec <load-gen-pod> -- wget -qO- http://travel-planner-galileo-service:8080/health
```
