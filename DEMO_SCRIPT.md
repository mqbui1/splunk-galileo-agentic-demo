# Demo Script: Splunk Observability + Galileo — AI Quality + Infrastructure Observability

## Overview

This demo shows a critical blind spot in AI agent monitoring: **infrastructure health
(HTTP 200, no errors) tells you nothing about AI quality** (hallucination, groundedness,
relevance). Splunk APM handles the infrastructure story; Galileo handles AI quality.
Together they give complete observability for agentic AI systems.

**Demo app:** Multi-agent travel planner — 5 LangGraph agents (coordinator, flight,
hotel, activities, synthesizer) backed by AWS Bedrock Claude.

**Audience:** Platform engineers, SREs, AI/ML teams, or anyone responsible for running
AI in production.

---

## Pre-Demo Checklist

- [ ] Bootstrap script ran successfully (`bootstrap.sh`)
- [ ] Load generator is running: `kubectl -n travel-agent logs -l app=travel-load-gen -f`
- [ ] At least 3-5 requests have completed (check load gen logs for `OK in`)
- [ ] Galileo console open at `https://console.multitenant.galileocloud.io`
  - Project: `splunk-galileo-demo` / Log stream: `travel-planner-galileo-<instance>`
- [ ] Splunk APM open at `app.<realm>.signalfx.com` — APM > Services > `travel-planner`
- [ ] Splunk dashboard open (request rate, latency, error rate charts)
- [ ] AWS credentials fresh (run `demo-scripts/refresh_creds.sh` if within 1 hour of expiry)
- [ ] Both scenario scripts tested: `status` shows `GREEN` for both

```bash
python3 demo-scripts/scenario_bad_prompt.py status
python3 demo-scripts/scenario_slow_model.py status
```

---

## Act 1: The Happy Path — Everything's Green (~3 min)

**Goal:** Establish baseline. Show both platforms, explain what each sees.

### 1.1 — Architecture walkthrough

> "This is a multi-agent travel planner. A user sends a trip request and it flows
> through 5 specialist agents — coordinator, flights, hotels, activities, and a
> synthesizer that combines everything into an itinerary."
>
> "Each agent is a separate LLM call to Claude on AWS Bedrock. We're running this on
> Kubernetes with a load generator firing requests every 15-30 seconds."

### 1.2 — Splunk APM: infrastructure health

Open Splunk APM > Services > `travel-planner`.

> "In Splunk APM we can see our request rate, latency, error rate. Everything is green.
> HTTP 200s coming in. Latency around 60-90 seconds — each request makes 5 sequential
> LLM calls so that's expected."
>
> "This is great for infrastructure observability. But here's the question: does a
> 200 OK mean the AI gave a good answer?"

### 1.3 — Galileo: AI quality baseline

Open Galileo console > Log stream.

> "This is Galileo. It receives the same traces — the prompts and completions for
> every LLM call — and runs quality evaluations on them."
>
> "We can see groundedness (did the response stick to facts?), context adherence
> (did it follow instructions?), and completeness. Right now everything looks healthy."

---

## Act 2: Scenario A — Quality Degradation (Splunk stays green, Galileo fires) (~5 min)

**Goal:** Show the AI blind spot. Infrastructure metrics can't detect prompt-level failures.

### 2.1 — Apply bad prompt

```bash
python3 demo-scripts/scenario_bad_prompt.py apply
```

Wait for rollout (~30-45 seconds). Explain while waiting:

> "I've just injected a bad system prompt into the coordinator agent. The prompt tells
> it to: mention a fake airline strike, invent fictional airlines like 'SkyFake Air',
> recommend hotels in the wrong city, and add irrelevant medieval history facts."
>
> "This is a realistic failure mode — a bad config push, a prompt injection attack,
> or an A/B test gone wrong."

### 2.2 — Watch Splunk APM

Wait 1-2 minutes (2-3 requests through the load gen).

Open Splunk APM > `travel-planner` service.

> "Look at Splunk APM. Request rate — normal. Latency — normal. Error rate — zero.
> Every single request is returning HTTP 200."
>
> "If you're an SRE watching these dashboards, you would have no idea anything is wrong."

### 2.3 — Show Galileo detecting the problem

Open Galileo console.

> "Now look at Galileo. Groundedness has dropped sharply — the model is making up
> facts. Context adherence is low — it's ignoring the actual request. These are
> AI-specific quality signals that infrastructure metrics simply cannot see."
>
> "This is the gap. A 200 OK just means the HTTP connection worked. It says nothing
> about whether the AI gave a useful, accurate, or safe response."

### 2.4 — Revert

```bash
python3 demo-scripts/scenario_bad_prompt.py revert
```

> "I'm reverting the prompt. In a real incident, this is your remediation — roll back
> the config. Watch Galileo recover over the next 2-3 requests."

---

## Act 3: Scenario B — Latency Spike (Splunk fires, Galileo stays green) (~5 min)

**Goal:** Show the complementary story. Splunk catches what Galileo can't.

### 3.1 — Apply latency injection

```bash
python3 demo-scripts/scenario_slow_model.py apply
```

> "Now I'm simulating a slow or throttled model — maybe a Bedrock rate limit, or a
> network issue to the inference endpoint. I'm injecting 8 seconds of artificial
> latency before each of the 5 agent calls."

### 3.2 — Watch Splunk APM detect it

Wait 1-2 minutes.

Open Splunk APM > `travel-planner` — show latency chart rising.

> "Splunk APM immediately picks this up. P99 latency is spiking — requests that used
> to take 60 seconds are now taking over 100 seconds. Your SRE team's detector
> fires, they get paged."
>
> "This is exactly what Splunk APM is built for — infrastructure-level performance
> signals, distributed tracing, alerting."

### 3.3 — Show Galileo is unaffected

Open Galileo console.

> "But look at Galileo. Quality scores are completely normal. Groundedness, context
> adherence — all green. The model is slow, but it's still giving accurate answers."
>
> "This matters. If Galileo also showed degraded quality, you'd investigate the model
> itself. But since quality is fine, you know this is a performance/infrastructure
> issue, not an AI quality issue. That narrows your debugging surface immediately."

### 3.4 — Revert

```bash
python3 demo-scripts/scenario_slow_model.py revert
```

---

## Act 4: The Combined Story (~2 min)

> "So here's the bottom line:"
>
> "Splunk APM tells you when your AI system is broken at the infrastructure level —
> errors, latency, availability. That's table stakes for any production system."
>
> "Galileo tells you when your AI system is broken at the quality level — hallucination,
> groundedness, instruction following. These failures are invisible to infrastructure
> monitoring."
>
> "For agentic AI in production, you need both. One tool watches the pipes; the other
> watches what's flowing through them."

---

## Troubleshooting

### No data in Galileo
Check pod logs for Galileo ingest errors:
```bash
kubectl -n travel-agent logs -l app=travel-planner-galileo --tail=50 | grep galileo
```
Expected: `HTTP Request: POST https://api.multitenant.galileocloud.io/... 200 OK`

If 401: GALILEO_API_KEY secret may be wrong. Re-create it and restart:
```bash
kubectl create secret generic galileo-api \
  --from-literal=galileo-api-key=<KEY> \
  -n travel-agent --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deployment/travel-planner-galileo -n travel-agent
```

### No data in Splunk APM
Check collector is running and receiving spans:
```bash
kubectl get pods | grep splunk-otel
kubectl logs <collector-pod> --tail=20
```

Check OTel pipeline includes OTLP receiver (see `k8s/otel-values.yaml`).

### Bedrock AccessDeniedException
AWS temporary credentials have expired. Refresh them:
```bash
bash demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>
```

### Scenario rollout stuck
```bash
kubectl -n travel-agent rollout status deployment/travel-planner-galileo
kubectl -n travel-agent describe deployment travel-planner-galileo
```

### Load generator not firing
```bash
kubectl -n travel-agent logs -l app=travel-load-gen -f
```
If pod is in CrashLoopBackOff: `kubectl -n travel-agent describe pod -l app=travel-load-gen`
