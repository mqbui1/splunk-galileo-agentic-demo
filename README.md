# Splunk Observability + Galileo: AI Quality + Infrastructure Observability

A live demo showing how **Splunk Observability Cloud** and **Galileo** complement
each other for complete observability of agentic AI systems running in Kubernetes.

## The Core Insight

Infrastructure monitoring (HTTP 200, latency, error rate) tells you *if* your AI
system is up. AI quality monitoring tells you *whether it's giving good answers*.
These are different failure modes — and you need both.

| What failed | Splunk APM | Galileo |
|---|---|---|
| Service is down / slow | Fires alert | Healthy |
| Bad prompt / hallucination | All green | Quality scores drop |
| Model throttled | Latency spikes | Quality unchanged |
| Prompt injection attack | No signal | Groundedness collapses |

## Demo App: Multi-Agent Travel Planner

A 5-agent LangGraph workflow backed by AWS Bedrock (Claude):

```
[User Request]
      |
      v
 [Coordinator] ──> [Flight Specialist]
                         |
                         v
                   [Hotel Specialist]
                         |
                         v
                 [Activity Specialist]
                         |
                         v
                  [Plan Synthesizer]
                         |
                         v
                  [Travel Itinerary]
```

Each agent call is instrumented with:
- **Splunk OTel** (`opentelemetry-instrument` + Splunk distro) — APM spans, metrics
- **Galileo** (`GalileoCallback`) — prompt/completion traces, quality evaluations

## Demo Scenarios

### Scenario A: Quality Degradation
Injects a hallucination-inducing system prompt into the coordinator agent.
- Splunk APM: stays green (HTTP 200, normal latency)
- Galileo: groundedness and context adherence drop sharply

### Scenario B: Latency Spike
Injects 8 seconds of artificial delay before each LLM call.
- Splunk APM: p99 latency spikes, detector fires
- Galileo: quality scores remain healthy

## Quick Start

### Prerequisites
- EC2 instance (Ubuntu 20.04+) with Docker
- Splunk Observability Cloud access token (ingest scope)
- Galileo API key
- AWS credentials with Bedrock invoke permissions

### Deploy

```bash
git clone https://github.com/mqbui1/splunk-galileo-agentic-demo
cd splunk-galileo-agentic-demo

export SPLUNK_ACCESS_TOKEN=<your-token>
export SPLUNK_REALM=us1
export GALILEO_API_KEY=<your-galileo-key>
export AWS_ACCESS_KEY_ID=<key-id>
export AWS_SECRET_ACCESS_KEY=<secret>
export AWS_SESSION_TOKEN=<session-token>

bash bootstrap.sh
```

Bootstrap takes ~5 minutes. When complete it prints the Galileo log stream URL
and kubectl commands for monitoring.

### Run Demo Scenarios

```bash
# Quality degradation scenario
python3 demo-scripts/scenario_bad_prompt.py apply
python3 demo-scripts/scenario_bad_prompt.py revert

# Latency spike scenario
python3 demo-scripts/scenario_slow_model.py apply
python3 demo-scripts/scenario_slow_model.py revert

# Check current state
python3 demo-scripts/scenario_bad_prompt.py status
python3 demo-scripts/scenario_slow_model.py status
```

### Refresh AWS Credentials

AWS STS session tokens expire. Refresh before a demo:

```bash
bash demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>
```

## Repo Structure

```
├── app/
│   ├── main.py              # LangGraph travel planner (dual-instrumented)
│   ├── requirements.txt
│   └── Dockerfile
├── load-gen/
│   ├── load_gen.py          # Continuous load generator (8 routes, 8 personas)
│   ├── requirements.txt
│   └── Dockerfile
├── k8s/
│   ├── namespace.yaml
│   ├── travel-planner.yaml  # Deployment + Service + ConfigMap
│   ├── load-gen.yaml        # Load generator Deployment
│   └── otel-values.yaml     # Splunk OTel Collector Helm values
├── demo-scripts/
│   ├── scenario_bad_prompt.py   # Scenario A: quality degradation
│   ├── scenario_slow_model.py   # Scenario B: latency spike
│   └── refresh_creds.sh         # AWS credential refresh
├── DEMO_SCRIPT.md           # Step-by-step demo guide
└── bootstrap.sh             # One-command deploy
```

## Architecture Notes

### Why a custom Bedrock wrapper?

The app uses a thin `BedrockConverseLLM(BaseChatModel)` wrapper around `boto3.converse()`
instead of `langchain_aws.ChatBedrockConverse`. This bypasses control-plane API calls
(`GetInferenceProfile`, `GetFoundationModel`) that require permissions the
`bedrock-inference-role` doesn't have. The wrapper is in `app/main.py`.

### OTel Collector configuration

The Splunk OTel Collector requires `send_otlp_histograms: true` on the signalfx
exporter to forward `http.server.duration` histogram metrics to Splunk Observability.
Without this, Flask request metrics don't appear in dashboards. See `k8s/otel-values.yaml`.

### Galileo integration

Galileo receives traces via `GalileoCallback` passed to LangGraph's `config.callbacks`.
The Galileo SDK posts to `https://api.multitenant.galileocloud.io/ingest/traces/<project-id>`
after each workflow run.

## Requirements

| Component | Version |
|---|---|
| Python | 3.11+ |
| galileo SDK | 2.3.0+ |
| splunk-opentelemetry | 2.8.0 |
| langchain | 0.3+ |
| langgraph | 0.2+ |
| k3d | 5.x |
| Helm | 3.x |
