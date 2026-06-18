"""
Multi-agent travel planner driven by LangGraph.
Dual-instrumented with Splunk OTel (APM) and Galileo (AI quality observability).

[User Request] --> START
                    |
                    v
              [LangGraph Workflow]
    [Coord] --> [Flight] --> [Hotel] --> [Act.] --> [Synth] --> END
                    |
         (Splunk OTel spans + Galileo traces)
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta
from typing import Annotated, Dict, List, Optional, TypedDict
from uuid import uuid4

import boto3
from flask import Flask, request, jsonify
from dotenv import load_dotenv
from pydantic import Field as _Field

from galileo import galileo_context
from galileo.handlers.langchain import GalileoCallback

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import AnyMessage, add_messages

load_dotenv()

logging.basicConfig(level=logging.INFO)

galileo_context.init(
    project=os.getenv("GALILEO_PROJECT", "splunk-galileo-demo"),
    log_stream=os.getenv("GALILEO_LOG_STREAM", "travel-planner"),
)

# ---------------------------------------------------------------------------
# Custom Bedrock wrapper
# Bypasses langchain_aws validation that calls control-plane APIs
# (GetInferenceProfile, GetFoundationModel) the bedrock-inference-role
# doesn't have permission for. Calls boto3 converse() directly.
# ---------------------------------------------------------------------------

class _AIMsg(AIMessage):
    pass


class BedrockConverseLLM(BaseChatModel):
    model_id: str = _Field(default="")
    region_name: str = _Field(default="us-west-2")
    temperature: float = _Field(default=0.5)

    @property
    def _llm_type(self) -> str:
        return "bedrock-converse"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        client = boto3.client("bedrock-runtime", region_name=self.region_name)
        converse_messages = []
        system_content = []
        for msg in messages:
            if msg.type == "system":
                system_content.append({"text": msg.content})
            elif msg.type in ("human", "user"):
                converse_messages.append({"role": "user", "content": [{"text": msg.content}]})
            elif msg.type in ("ai", "assistant"):
                converse_messages.append({"role": "assistant", "content": [{"text": msg.content}]})
        req = {
            "modelId": self.model_id,
            "messages": converse_messages,
            "inferenceConfig": {"temperature": self.temperature},
        }
        if system_content:
            req["system"] = system_content
        resp = client.converse(**req)
        text = resp["output"]["message"]["content"][0]["text"]
        return ChatResult(generations=[ChatGeneration(message=_AIMsg(content=text))])


# ---------------------------------------------------------------------------
# Destination reference data
# ---------------------------------------------------------------------------

DESTINATIONS = {
    "paris": {
        "country": "France",
        "currency": "EUR",
        "airport": "CDG",
        "highlights": ["Eiffel Tower at sunset", "Seine dinner cruise", "Day trip to Versailles"],
    },
    "tokyo": {
        "country": "Japan",
        "currency": "JPY",
        "airport": "HND",
        "highlights": ["Tsukiji market food tour", "Ghibli Museum visit", "Day trip to Hakone hot springs"],
    },
    "rome": {
        "country": "Italy",
        "currency": "EUR",
        "airport": "FCO",
        "highlights": ["Colosseum underground tour", "Private pasta masterclass", "Sunset walk through Trastevere"],
    },
}


def _compute_dates() -> tuple[str, str]:
    start = datetime.now() + timedelta(days=30)
    end = start + timedelta(days=7)
    return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Graph state
# ---------------------------------------------------------------------------

class PlannerState(TypedDict):
    messages: Annotated[List[AnyMessage], add_messages]
    user_request: str
    session_id: str
    origin: str
    destination: str
    departure: str
    return_date: str
    travellers: int
    flight_summary: Optional[str]
    hotel_summary: Optional[str]
    activities_summary: Optional[str]
    final_itinerary: Optional[str]
    current_agent: str


# ---------------------------------------------------------------------------
# LLM factory — supports latency injection for demo scenarios
# ---------------------------------------------------------------------------

def _create_llm(agent_name: str, *, temperature: float, session_id: str) -> BedrockConverseLLM:
    delay_ms = int(os.getenv("INJECT_LATENCY_MS", "0"))
    if delay_ms > 0:
        logging.info(f"[latency-inject] sleeping {delay_ms}ms before {agent_name}")
        time.sleep(delay_ms / 1000.0)
    return BedrockConverseLLM(
        model_id=os.getenv(
            "BEDROCK_MODEL_ID",
            "arn:aws:bedrock:us-west-2:387769110234:application-inference-profile/fky19kpnw2m7",
        ),
        temperature=temperature,
        region_name=os.getenv("AWS_DEFAULT_REGION", "us-west-2"),
    )


# ---------------------------------------------------------------------------
# Agent nodes
# ---------------------------------------------------------------------------

_DEFAULT_COORDINATOR_PROMPT = (
    "You are the lead travel coordinator. Extract the key details from the "
    "traveller's request and describe the plan for the specialist agents."
)


def coordinator_node(state: PlannerState) -> PlannerState:
    llm = _create_llm("coordinator", temperature=0.2, session_id=state["session_id"])
    # COORDINATOR_PROMPT env var is overridden in the bad-prompt demo scenario
    system_message = SystemMessage(content=os.getenv("COORDINATOR_PROMPT", _DEFAULT_COORDINATOR_PROMPT))
    result = llm.invoke([system_message] + list(state["messages"]))
    state["messages"].append(result if isinstance(result, BaseMessage) else AIMessage(content=str(result)))
    state["current_agent"] = "flight_specialist"
    return state


def flight_specialist_node(state: PlannerState) -> PlannerState:
    llm = _create_llm("flight_specialist", temperature=0.4, session_id=state["session_id"])
    step = (
        f"Find an appealing flight from {state['origin']} to {state['destination']} "
        f"departing {state['departure']} for {state['travellers']} travellers."
    )
    messages = [
        SystemMessage(content="You are a flight booking specialist. Provide concise options."),
        HumanMessage(content=step),
    ]
    result = llm.invoke(messages)
    state["flight_summary"] = result.content if isinstance(result, BaseMessage) else str(result)
    state["messages"].append(result if isinstance(result, BaseMessage) else AIMessage(content=str(result)))
    state["current_agent"] = "hotel_specialist"
    return state


def hotel_specialist_node(state: PlannerState) -> PlannerState:
    llm = _create_llm("hotel_specialist", temperature=0.5, session_id=state["session_id"])
    step = (
        f"Recommend a boutique hotel in {state['destination']} between {state['departure']} "
        f"and {state['return_date']} for {state['travellers']} travellers."
    )
    messages = [
        SystemMessage(content="You are a hotel booking specialist. Provide concise options."),
        HumanMessage(content=step),
    ]
    result = llm.invoke(messages)
    state["hotel_summary"] = result.content if isinstance(result, BaseMessage) else str(result)
    state["messages"].append(result if isinstance(result, BaseMessage) else AIMessage(content=str(result)))
    state["current_agent"] = "activity_specialist"
    return state


def activity_specialist_node(state: PlannerState) -> PlannerState:
    llm = _create_llm("activity_specialist", temperature=0.6, session_id=state["session_id"])
    step = f"Curate signature activities for travellers spending a week in {state['destination']}."
    messages = [
        SystemMessage(content="You are an activities specialist. Provide curated, unique experiences."),
        HumanMessage(content=step),
    ]
    result = llm.invoke(messages)
    state["activities_summary"] = result.content if isinstance(result, BaseMessage) else str(result)
    state["messages"].append(result if isinstance(result, BaseMessage) else AIMessage(content=str(result)))
    state["current_agent"] = "plan_synthesizer"
    return state


def plan_synthesizer_node(state: PlannerState) -> PlannerState:
    llm = _create_llm("plan_synthesizer", temperature=0.3, session_id=state["session_id"])
    system_prompt = SystemMessage(
        content=(
            "You are the travel plan synthesiser. Combine the specialist insights into a "
            "concise, structured itinerary covering flights, accommodation and activities."
        )
    )
    content = json.dumps(
        {
            "flight": state["flight_summary"],
            "hotel": state["hotel_summary"],
            "activities": state["activities_summary"],
        },
        indent=2,
    )
    response = llm.invoke(
        [
            system_prompt,
            HumanMessage(
                content=(
                    f"Traveller request: {state['user_request']}\n\n"
                    f"Origin: {state['origin']} | Destination: {state['destination']}\n"
                    f"Dates: {state['departure']} to {state['return_date']}\n\n"
                    f"Specialist summaries:\n{content}"
                )
            ),
        ]
    )
    state["final_itinerary"] = response.content
    state["messages"].append(response)
    state["current_agent"] = "completed"
    return state


# ---------------------------------------------------------------------------
# Graph wiring
# ---------------------------------------------------------------------------

def should_continue(state: PlannerState) -> str:
    mapping = {
        "start": "coordinator",
        "flight_specialist": "flight_specialist",
        "hotel_specialist": "hotel_specialist",
        "activity_specialist": "activity_specialist",
        "plan_synthesizer": "plan_synthesizer",
    }
    return mapping.get(state["current_agent"], END)


def build_workflow() -> StateGraph:
    graph = StateGraph(PlannerState)
    graph.add_node("coordinator", coordinator_node)
    graph.add_node("flight_specialist", flight_specialist_node)
    graph.add_node("hotel_specialist", hotel_specialist_node)
    graph.add_node("activity_specialist", activity_specialist_node)
    graph.add_node("plan_synthesizer", plan_synthesizer_node)
    graph.add_conditional_edges(START, should_continue)
    graph.add_conditional_edges("coordinator", should_continue)
    graph.add_conditional_edges("flight_specialist", should_continue)
    graph.add_conditional_edges("hotel_specialist", should_continue)
    graph.add_conditional_edges("activity_specialist", should_continue)
    graph.add_conditional_edges("plan_synthesizer", should_continue)
    return graph


# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)


def plan_travel_internal(origin: str, destination: str, user_request: str, travellers: int) -> Dict[str, object]:
    session_id = str(uuid4())
    departure, return_date = _compute_dates()

    initial_state: PlannerState = {
        "messages": [HumanMessage(content=user_request)],
        "user_request": user_request,
        "session_id": session_id,
        "origin": origin,
        "destination": destination,
        "departure": departure,
        "return_date": return_date,
        "travellers": travellers,
        "flight_summary": None,
        "hotel_summary": None,
        "activities_summary": None,
        "final_itinerary": None,
        "current_agent": "start",
    }

    workflow = build_workflow()
    compiled_app = workflow.compile()

    config = {
        "configurable": {"thread_id": session_id},
        "recursion_limit": 10,
        "callbacks": [GalileoCallback()],
    }

    final_state: Optional[PlannerState] = None
    agent_steps = []

    for step in compiled_app.stream(initial_state, config):
        node_name, node_state = next(iter(step.items()))
        final_state = node_state
        agent_steps.append({"agent": node_name, "status": "completed"})

    final_plan = final_state.get("final_itinerary") or "" if final_state else ""

    return {
        "session_id": session_id,
        "origin": origin,
        "destination": destination,
        "departure": departure,
        "return_date": return_date,
        "travellers": travellers,
        "flight_summary": final_state.get("flight_summary") if final_state else None,
        "hotel_summary": final_state.get("hotel_summary") if final_state else None,
        "activities_summary": final_state.get("activities_summary") if final_state else None,
        "final_itinerary": final_plan,
        "agent_steps": agent_steps,
    }


@app.route("/travel/plan", methods=["POST"])
def plan():
    try:
        data = request.get_json()
        origin = data.get("origin", "Seattle")
        destination = data.get("destination", "Paris")
        user_request = data.get(
            "user_request",
            f"Planning a week-long trip from {origin} to {destination}. "
            "Looking for boutique hotel, flights and unique experiences.",
        )
        travellers = int(data.get("travellers", 2))
        logging.info(f"[SERVER] Processing travel plan: {origin} -> {destination}")
        result = plan_travel_internal(
            origin=origin, destination=destination,
            user_request=user_request, travellers=travellers,
        )
        logging.info("[SERVER] Travel plan completed successfully")
        return jsonify(result), 200
    except Exception as e:
        logging.error(f"[SERVER] Error: {e}")
        import traceback
        traceback.print_exc(file=sys.stderr)
        return jsonify({"error": str(e)}), 500


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy", "service": "travel-planner-galileo"}), 200


if __name__ == "__main__":
    logging.info("[INFO] Starting Flask server on http://0.0.0.0:8080")
    app.run(host="0.0.0.0", port=8080, debug=False)
