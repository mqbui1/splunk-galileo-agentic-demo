# Splunk Observability + Galileo: AI Quality + Infrastructure Observability

A live demo showing how **Splunk Observability Cloud** and **Galileo** complement
each other for complete observability of agentic AI systems running in Kubernetes.

## The Core Insight

Infrastructure monitoring tells you *if* your AI system is up. AI quality monitoring
tells you *whether it's giving good answers*. These are different failure modes that
require different tools.

| Failure mode | Splunk APM | Galileo |
|---|---|---|
| Service is down / slow | Fires alert | Healthy (no completions) |
| Bad prompt / hallucination | All green — HTTP 200 | Groundedness drops |
| Model throttled / slow | Latency spikes | Quality unchanged |
| Prompt injection attack | No signal | Context adherence collapses |
| Expired credentials | Error rate spike | No completions |

## Demo App: Multi-Agent Travel Planner

A 5-agent LangGraph workflow backed by AWS Bedrock (Claude Sonnet 4.6):

```
[User Request]
      │
      ▼
 [Coordinator]          ← system prompt can be swapped for Scenario A
      │
      ▼
[Flight Specialist]
      │
      ▼
[Hotel Specialist]
      │
      ▼
[Activity Specialist]
      │
      ▼
[Plan Synthesizer]
      │
      ▼
 [Travel Itinerary]  → Galileo (quality eval)  +  Splunk APM (traces/metrics)
```

Each request makes **5 sequential Bedrock calls** (~60-90s end-to-end).
The load generator fires requests every 15-30 seconds.

## Demo Scenarios

### Scenario A: Quality Degradation (AI blind spot)
Patches the coordinator's system prompt to inject hallucination instructions.

```bash
python3 demo-scripts/scenario_bad_prompt.py apply    # inject bad prompt
python3 demo-scripts/scenario_bad_prompt.py revert   # restore original
```

- **Splunk APM**: HTTP 200, normal latency, zero errors — completely green
- **Galileo**: groundedness and context adherence drop sharply within 2-3 requests

The injected prompt instructs the coordinator to: invent fake airlines (SkyFake Air,
CloudHopper), claim flights are cancelled due to a strike, recommend hotels in the
wrong city, and add irrelevant medieval history facts.

### Scenario B: Latency Spike (infra problem, AI quality intact)
Injects artificial delay before each LLM call, simulating a throttled or slow model.

```bash
python3 demo-scripts/scenario_slow_model.py apply    # inject 8s/agent delay
python3 demo-scripts/scenario_slow_model.py revert   # restore normal latency
```

- **Splunk APM**: p99 latency climbs from ~90s to ~130s
- **Galileo**: quality scores unchanged — the model is slow but still accurate

## Quick Start

### Prerequisites
- EC2 instance (Ubuntu 20.04+, recommended: m5.2xlarge or larger) with Docker
- Splunk Observability Cloud access token (ingest + API scope)
- Galileo API key (`https://console.multitenant.galileocloud.io`)
- AWS credentials for `bedrock-inference-role` (STS session token)

### Deploy

```bash
git clone https://github.com/mqbui1/splunk-galileo-agentic-demo
cd splunk-galileo-agentic-demo

export SPLUNK_ACCESS_TOKEN=<ingest-token>
export SPLUNK_REALM=us1
export GALILEO_API_KEY=<galileo-api-key>
export AWS_ACCESS_KEY_ID=<key-id>
export AWS_SECRET_ACCESS_KEY=<secret>
export AWS_SESSION_TOKEN=<session-token>   # required — role uses STS

bash bootstrap.sh
```

Bootstrap takes ~5-8 minutes. It prints Galileo log stream URL and APM links on completion.

### Before Every Demo — Refresh AWS Credentials

AWS STS session tokens expire every few hours. Always refresh before presenting:

```bash
# On EC2:
bash demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>

# Signs of expired creds: load gen shows HTTP 500, pod logs show
# "botocore.exceptions.ExpiredTokenException"
```

### Check Everything Is Healthy

```bash
# All pods running?
kubectl -n travel-agent get pods

# Requests succeeding? (look for "OK in Xs" lines)
kubectl -n travel-agent logs -l app=travel-load-gen -f

# Galileo receiving data? (look for "200 OK" on galileocloud.io)
kubectl -n travel-agent logs -l app=travel-planner-galileo -f | grep galileo

# Scenario status
python3 demo-scripts/scenario_bad_prompt.py status
python3 demo-scripts/scenario_slow_model.py status
```

## Splunk Dashboard

Dashboard: `https://app.us1.signalfx.com/#/dashboard/HLEu_zcA4AE`

| Chart | Metric | What it shows |
|---|---|---|
| Request Rate | `traces.count` (sf_error=false) | Successful requests/min |
| Latency Percentiles | `traces.duration.ns.{median,p90,p99}` scaled to ms | p50/p90/p99 for `/travel/plan` |
| Error Rate | `traces.count` (sf_error=true) | Failed requests/min |
| Request Rate vs Errors | Both on one chart | Shows the split |

All charts filter on `sf_service=travel-planner`, `sf_environment=agentic-ai-galileo-d88f`,
`sf_operation=POST /travel/plan`.

> **Note:** APM metrics use `sf_service`/`sf_environment` dimensions (not
> `service.name`/`deployment.environment`) and `traces.*` metric names (not
> `http.server.duration.*` or `service.request.*`). The Splunk OTel Collector's
> `resource/add_environment` processor converts resource attributes to these APM dimensions.

## Galileo Console

URL: `https://console.multitenant.galileocloud.io`
Project: `splunk-galileo-demo`
Log stream: `travel-planner-galileo-<instance-prefix>` (e.g. `travel-planner-galileo-d88f`)

Quality metrics evaluated per LLM call:
- **Groundedness** — does the response stick to facts?
- **Context adherence** — does it follow the system prompt?
- **Completeness** — does it fully answer the request?

## Repo Structure

```
├── app/
│   ├── main.py              # LangGraph travel planner (dual-instrumented)
│   ├── requirements.txt
│   └── Dockerfile           # CMD: opentelemetry-instrument python main.py
├── load-gen/
│   ├── load_gen.py          # Continuous load gen (8 origins, 8 destinations, 8 personas)
│   ├── requirements.txt
│   └── Dockerfile
├── k8s/
│   ├── namespace.yaml
│   ├── travel-planner.yaml  # Deployment + Service + ConfigMap (instance-specific values)
│   ├── load-gen.yaml
│   └── otel-values.yaml     # Splunk OTel Collector Helm overrides
├── demo-scripts/
│   ├── scenario_bad_prompt.py   # Scenario A: quality degradation
│   ├── scenario_slow_model.py   # Scenario B: latency spike
│   └── refresh_creds.sh         # AWS STS credential refresh
├── DEMO_SCRIPT.md           # Step-by-step presenter guide
└── bootstrap.sh             # One-command deploy
```

## Architecture Notes

### Custom Bedrock wrapper

`app/main.py` uses `BedrockConverseLLM(BaseChatModel)` — a thin boto3 wrapper —
instead of `langchain_aws.ChatBedrockConverse`. This bypasses control-plane API calls
(`GetInferenceProfile`, `GetFoundationModel`) that the `bedrock-inference-role` IAM role
doesn't permit. The wrapper calls `boto3.client("bedrock-runtime").converse()` directly.

### OTel auto-instrumentation

The Dockerfile runs `opentelemetry-instrument python main.py`. The `opentelemetry-instrument`
binary (from `splunk-opentelemetry==2.8.0`) sets `PYTHONPATH` to include a `sitecustomize.py`
that initializes the SDK, then `os.execl()`s into Python (Python becomes PID 1). This is
normal — OTel IS running even though PID 1 shows `python`.

### OTel Collector — critical config

`k8s/otel-values.yaml` overrides two things:
1. `send_otlp_histograms: true` on the signalfx exporter — required for histogram metrics
2. Explicit `receivers: [otlp, jaeger, zipkin]` in the traces pipeline — prevents the
   Helm default from overwriting receiver wiring when you add custom exporter config

Without the receivers list, the Helm upgrade removes OTLP from the traces pipeline and
spans stop flowing.

### APM metric naming

Splunk APM computes metrics from traces with these names and dimensions:

| Metric | Dimensions |
|---|---|
| `traces.count` | `sf_service`, `sf_environment`, `sf_operation`, `sf_error` |
| `traces.duration.ns.{median,p90,p99,max,min}` | same + value in nanoseconds |

Use `sf_operation='POST /travel/plan'` to get end-to-end request metrics.

### Galileo integration

`GalileoCallback()` is passed to LangGraph's `config["callbacks"]`. After each
workflow run, the SDK posts all prompts+completions to:
`https://api.multitenant.galileocloud.io/ingest/traces/<project-id>`

## Requirements

| Component | Version |
|---|---|
| Python | 3.11+ |
| galileo SDK | 2.3.0+ |
| splunk-opentelemetry | 2.8.0 |
| opentelemetry-instrumentation-flask | 0.59b0 |
| langchain / langchain-core | 0.3+ |
| langgraph | 0.2+ |
| k3d | 5.x |
| Helm | 3.x |
| AWS Bedrock model | Claude Sonnet 4.6 (application inference profile) |
