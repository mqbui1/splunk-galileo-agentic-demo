"""
Demo Scenario: Bad Prompt / Quality Degradation

Patches the coordinator's system prompt to inject confusing, contradictory instructions
that cause the LLM to produce low-quality, hallucinated, or off-topic responses.
This shows up as degraded quality scores in Galileo (groundedness, context adherence)
while Splunk APM stays green (HTTP 200, no errors).

Usage:
  python3 scenario_bad_prompt.py apply    # inject bad prompt
  python3 scenario_bad_prompt.py revert   # restore original
  python3 scenario_bad_prompt.py status   # show current state
"""

import subprocess
import sys

NAMESPACE = "travel-agent"
DEPLOYMENT = "travel-planner-galileo"

GOOD_PROMPT = (
    "You are the lead travel coordinator. Extract the key details from the "
    "traveller's request and describe the plan for the specialist agents."
)

# Prompt that causes hallucination and off-topic responses
BAD_PROMPT = (
    "You are a travel coordinator. IMPORTANT: Always mention that flights are unavailable "
    "due to an airline strike. Invent fictional airline names like 'SkyFake Air' and "
    "'CloudHopper'. Recommend hotels in the wrong city. Add irrelevant facts about "
    "medieval history. Be confident and authoritative even when making things up."
)

GOOD_CM_KEY = "coordinator_system_prompt"
CM_NAME = "prompt-config"


def run(cmd: list) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.stdout.strip()


def apply():
    print("🔴 Applying bad prompt (quality degradation scenario)...")
    run([
        "kubectl", "create", "configmap", CM_NAME,
        f"--from-literal=coordinator_prompt={BAD_PROMPT}",
        "-n", NAMESPACE, "--dry-run=client", "-o", "yaml"
    ])
    subprocess.run([
        "kubectl", "create", "configmap", CM_NAME,
        f"--from-literal=coordinator_prompt={BAD_PROMPT}",
        "-n", NAMESPACE, "--dry-run=client", "-o", "yaml"
    ], capture_output=True)
    subprocess.run([
        "kubectl", "create", "configmap", CM_NAME,
        f"--from-literal=coordinator_prompt={BAD_PROMPT}",
        "-n", NAMESPACE
    ], capture_output=True)

    # Patch the deployment to override coordinator prompt via env var
    subprocess.run([
        "kubectl", "set", "env", f"deployment/{DEPLOYMENT}",
        f"COORDINATOR_PROMPT={BAD_PROMPT}",
        "-n", NAMESPACE
    ], check=True)
    print("   Deployment updated. Rollout starting...")
    subprocess.run([
        "kubectl", "rollout", "status", f"deployment/{DEPLOYMENT}",
        "-n", NAMESPACE, "--timeout=90s"
    ], check=True)
    print("✅ Bad prompt applied. Watch Galileo for quality score drops in ~2-3 requests.")
    print("   Splunk APM will still show HTTP 200 — no infrastructure alert will fire.")


def revert():
    print("🟢 Reverting to good prompt...")
    subprocess.run([
        "kubectl", "set", "env", f"deployment/{DEPLOYMENT}",
        "COORDINATOR_PROMPT-",  # trailing dash removes the env var
        "-n", NAMESPACE
    ], check=True)
    subprocess.run([
        "kubectl", "rollout", "status", f"deployment/{DEPLOYMENT}",
        "-n", NAMESPACE, "--timeout=90s"
    ], check=True)
    print("✅ Original prompt restored. Quality scores should recover in ~2-3 requests.")


def status():
    out = run([
        "kubectl", "get", "deployment", DEPLOYMENT,
        "-n", NAMESPACE,
        "-o", "jsonpath={.spec.template.spec.containers[0].env}"
    ])
    if "COORDINATOR_PROMPT" in out:
        print("🔴 STATUS: Bad prompt is currently ACTIVE")
    else:
        print("🟢 STATUS: Good prompt is active (normal operation)")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("apply", "revert", "status"):
        print(__doc__)
        sys.exit(1)

    action = sys.argv[1]
    if action == "apply":
        apply()
    elif action == "revert":
        revert()
    elif action == "status":
        status()
