"""Synthetic Codex app-server for the packaging tests. Uses stdin/stdout only."""

import json
import re
import sys
import uuid

MODELS = ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol")
LEVELS = ("low", "medium", "high")
COUNTERS = ("inputTokens", "cachedInputTokens", "outputTokens", "totalTokens", "reasoningOutputTokens")


def send(**message):
    print(json.dumps(message), flush=True)


def event(method, **params):
    send(method=method, params={"threadId": thread_id, **params})


thread_id = str(uuid.uuid4())
model, effort = MODELS[0], "low"
total = dict.fromkeys(COUNTERS, 0)
for line in sys.stdin:
    msg = json.loads(line)
    method, request_id = msg.get("method"), msg.get("id")
    if request_id is None:
        continue
    params = msg.get("params") or {}
    if method == "initialize":
        result = {}
    elif method == "model/list":
        result = {
            "data": [
                {"id": name, "model": name, "displayName": name, "hidden": False,
                 "defaultReasoningEffort": "low",
                 "supportedReasoningEfforts": [{"reasoningEffort": level} for level in LEVELS]}
                for name in MODELS
            ],
            "nextCursor": None,
        }
    elif method == "thread/start":
        assert params["ephemeral"] is True
        assert params["sandbox"] == "read-only" and params["approvalPolicy"] == "never"
        thread_id = str(uuid.uuid4())
        total = dict.fromkeys(COUNTERS, 0)
        model = params.get("model") or model
        effort = params.get("config", {}).get("model_reasoning_effort") or effort
        result = {
            "thread": {"id": thread_id}, "model": model, "reasoningEffort": effort,
            "modelProvider": "openai", "approvalPolicy": "never",
            "sandbox": {"type": "readOnly", "networkAccess": False},
        }
    elif method == "thread/read":
        result = {"thread": {"id": thread_id, "model": model, "reasoningEffort": effort}}
    elif method == "turn/start":
        assert params["threadId"] == thread_id and params["approvalPolicy"] == "never"
        assert params["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}
        model, effort = params["model"], params["effort"]
        assert model in MODELS and effort in LEVELS
        turn_id = str(uuid.uuid4())
        turn = {"id": turn_id, "status": "inProgress", "items": []}
        event("thread/settings/updated", threadSettings={"model": model, "effort": effort})
        send(id=request_id, result={"turn": turn})
        event("turn/started", turn=turn)
        assessed = {"decision": "advice", "can_write": False}
        event("item/completed", turnId=turn_id, item={
            "id": "assessment", "type": "mcpToolCall", "server": "codriver8z", "tool": "assess",
            "status": "completed", "result": {
                "content": [{"type": "text", "text": json.dumps(assessed)}],
                "structuredContent": assessed, "isError": False,
            },
        })
        proof = re.findall(r"CDW-[0-9A-F]{8}", json.dumps(params["input"]))
        body = "Fixture answer. " + " ".join(proof)
        message = {"id": "answer", "type": "agentMessage", "phase": "final_answer", "text": body}
        event("item/started", turnId=turn_id, item=dict(message, text=""))
        event("item/agentMessage/delta", turnId=turn_id, itemId="answer", delta=body)
        event("item/completed", turnId=turn_id, item=message)
        last = dict(zip(COUNTERS, (100, 25, 30, 130, 0), strict=True))
        for key in total:
            total[key] += last[key]
        event("thread/tokenUsage/updated", turnId=turn_id, tokenUsage={"total": total, "last": last})
        event("turn/completed", turn=dict(turn, status="completed", items=[message]))
        continue
    elif method in ("thread/unsubscribe", "turn/interrupt"):
        result = {}
    else:
        send(id=request_id, error={"code": -32601, "message": f"Unsupported fixture method {method}"})
        continue
    send(id=request_id, result=result)
