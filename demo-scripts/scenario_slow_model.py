"""
Demo Scenario: Slow Model / Latency Spike

Injects artificial latency before each LLM call in the travel planner,
simulating a slow or throttled model. This shows up as elevated p99 latency
and request duration in Splunk APM while Galileo quality scores remain healthy.

Usage:
  python3 scenario_slow_model.py apply    # inject 8s latency per agent
  python3 scenario_slow_model.py revert   # restore normal latency
  python3 scenario_slow_model.py status   # show current state
"""

import subprocess
import sys

NAMESPACE = "travel-agent"
DEPLOYMENT = "travel-planner-galileo"
LATENCY_MS = 8000  # 8s per agent call x 5 agents = ~40s added per request


def apply():
    print("🔴 Applying latency injection (slow model scenario)...")
    subprocess.run(
        [
            "kubectl", "set", "env", f"deployment/{DEPLOYMENT}",
            f"INJECT_LATENCY_MS={LATENCY_MS}",
            "-n", NAMESPACE,
        ],
        check=True,
    )
    subprocess.run(
        [
            "kubectl", "rollout", "status", f"deployment/{DEPLOYMENT}",
            "-n", NAMESPACE, "--timeout=90s",
        ],
        check=True,
    )
    print(f"   Latency injection active: +{LATENCY_MS}ms per agent call.")
    print("✅ Watch Splunk APM for rising p99 latency on travel-planner service.")
    print("   Galileo quality scores will remain green — AI quality is unaffected.")


def revert():
    print("🟢 Removing latency injection...")
    subprocess.run(
        [
            "kubectl", "set", "env", f"deployment/{DEPLOYMENT}",
            "INJECT_LATENCY_MS-",  # trailing dash removes the env var
            "-n", NAMESPACE,
        ],
        check=True,
    )
    subprocess.run(
        [
            "kubectl", "rollout", "status", f"deployment/{DEPLOYMENT}",
            "-n", NAMESPACE, "--timeout=90s",
        ],
        check=True,
    )
    print("✅ Normal latency restored. APM latency should recover in ~2-3 requests.")


def status():
    out = subprocess.run(
        [
            "kubectl", "get", "deployment", DEPLOYMENT,
            "-n", NAMESPACE,
            "-o", "jsonpath={.spec.template.spec.containers[0].env}",
        ],
        capture_output=True,
        text=True,
    ).stdout
    if "INJECT_LATENCY_MS" in out:
        print("🔴 STATUS: Latency injection is currently ACTIVE")
    else:
        print("🟢 STATUS: Normal latency (no injection active)")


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
