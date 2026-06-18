"""
Load generator for the Galileo + Splunk demo.
Fires varied travel planning requests continuously to produce live telemetry.
"""

import json
import logging
import os
import random
import time
import urllib.request
import urllib.error
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

TARGET_URL = os.getenv("TARGET_URL", "http://travel-planner-galileo-service:8080/travel/plan")
MIN_DELAY = float(os.getenv("MIN_DELAY_SECONDS", "20"))
MAX_DELAY = float(os.getenv("MAX_DELAY_SECONDS", "45"))

ORIGINS = ["New York", "Seattle", "Chicago", "London", "Sydney", "Toronto", "Berlin", "Singapore"]
DESTINATIONS = ["Paris", "Tokyo", "Rome", "Bali", "Barcelona", "New Zealand", "Kyoto", "Lisbon"]

PERSONAS = [
    ("adventure couple",   "adventurous couple who loves hiking and local food"),
    ("luxury solo",        "solo traveller looking for 5-star hotels and fine dining"),
    ("budget backpacker",  "budget-conscious backpacker wanting hostels and street food"),
    ("family with kids",   "family of 4 with two young children, need kid-friendly activities"),
    ("remote worker",      "digital nomad who needs good wifi and co-working spaces"),
    ("foodie duo",         "two food enthusiasts obsessed with Michelin-starred restaurants"),
    ("honeymoon couple",   "newlyweds celebrating their honeymoon, want romance and luxury"),
    ("history buff",       "history teacher passionate about museums and ancient sites"),
]

TRAVELLER_COUNTS = [1, 2, 2, 2, 3, 4]  # weighted toward 2

def make_request(origin: str, destination: str, persona_label: str, persona_desc: str, travellers: int) -> dict:
    user_request = (
        f"Plan a 7-day trip from {origin} to {destination} for {travellers} traveller(s). "
        f"We are {persona_desc}. Include flights, accommodation and daily activities."
    )
    payload = {
        "origin": origin,
        "destination": destination,
        "travellers": travellers,
        "user_request": user_request,
    }
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        TARGET_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def run():
    request_count = 0
    error_count = 0

    logging.info(f"Load generator started. Target: {TARGET_URL}")
    logging.info(f"Delay between requests: {MIN_DELAY}–{MAX_DELAY}s")

    while True:
        origin = random.choice(ORIGINS)
        destination = random.choice([d for d in DESTINATIONS if d.lower() != origin.lower()])
        persona_label, persona_desc = random.choice(PERSONAS)
        travellers = random.choice(TRAVELLER_COUNTS)

        request_count += 1
        logging.info(
            f"[req #{request_count}] {origin} → {destination} | {travellers} traveller(s) | {persona_label}"
        )

        start = time.time()
        try:
            result = make_request(origin, destination, persona_label, persona_desc, travellers)
            elapsed = time.time() - start
            steps = [s["agent"] for s in result.get("agent_steps", [])]
            logging.info(
                f"[req #{request_count}] OK in {elapsed:.1f}s | steps={steps} | session={result.get('session_id','')[:8]}"
            )
        except urllib.error.HTTPError as e:
            error_count += 1
            elapsed = time.time() - start
            logging.error(f"[req #{request_count}] HTTP {e.code} after {elapsed:.1f}s (total errors: {error_count})")
        except Exception as e:
            error_count += 1
            elapsed = time.time() - start
            logging.error(f"[req #{request_count}] ERROR after {elapsed:.1f}s: {e} (total errors: {error_count})")

        delay = random.uniform(MIN_DELAY, MAX_DELAY)
        logging.info(f"Sleeping {delay:.1f}s before next request...")
        time.sleep(delay)


if __name__ == "__main__":
    run()
