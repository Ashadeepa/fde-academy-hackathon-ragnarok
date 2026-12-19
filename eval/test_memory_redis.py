"""Redis-backed conversation memory, against a fake Upstash REST server (no network, no credentials).

    python eval/test_memory_redis.py
"""
import json
import os
import sys

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
for k in ("TYPESAFE_API_KEY", "PINECONE_API_KEY", "SARVAM_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
    os.environ.pop(k, None)
from memory import ConversationMemory, Redis  # noqa: E402
from assistant import Assistant  # noqa: E402

DATA, TTLS, DOWN = {}, {}, {"on": False}


def fake(request: httpx.Request) -> httpx.Response:
    if DOWN["on"]:
        raise httpx.ConnectError("redis down")
    cmd = json.loads(request.content)
    op, key = cmd[0], cmd[1]
    if op == "GET":
        return httpx.Response(200, json={"result": DATA.get(key)})
    if op == "SET":
        DATA[key] = cmd[2]
        TTLS[key] = int(cmd[4]) if len(cmd) > 4 and cmd[3] == "EX" else None
        return httpx.Response(200, json={"result": "OK"})
    return httpx.Response(400, json={"error": "unsupported"})


fails = []


def check(name, ok, detail=""):
    print(f"{'OK ' if ok else 'XX '} {name:<40} {detail}")
    if not ok:
        fails.append(name)


def make():
    return ConversationMemory(redis=Redis("https://fake.upstash.io", "t", transport=httpx.MockTransport(fake)))


A = Assistant(os.path.join(ROOT, "data"))
user = {"id": "CU-12225", "role": "customer"}
A.memory = make()
A.ask("What is the status of my claim CL-26-0001847?", user, "r1")
check("turn is stored in redis with a TTL", len(DATA) == 1 and list(TTLS.values())[0] == A.memory.ttl, str(list(DATA)))
key = list(DATA)[0]
check("key is namespaced and scoped", key.startswith("lanesure:mem:customer:CU-12225:r1"), key)

# a different "instance" (fresh object, empty local state) still sees the conversation
A.memory = make()
r = A.ask("And how much will it pay once it is approved?", user, "r1")
check("follow-up served by another instance", r["value"] == 19940 and "claims" in r["debug"]["carried"], f"value {r['value']}")

# another user with the same conversation id gets nothing
r = A.ask("And how much will it pay?", {"id": "CU-10625", "role": "customer"}, "r1")
check("other user, same conversation id", "CL-26-0001847" not in r["answer"], r["answer"][:50])

# redis down: falls back to in-process, keeps answering
DOWN["on"] = True
A.memory = make()
a = A.ask("What is the status of my claim CL-26-0001184?", {"id": "CU-11738", "role": "customer"}, "r2")
b = A.ask("And how much was paid on it?", {"id": "CU-11738", "role": "customer"}, "r2")
check("redis down: answers continue", a["value"] == "settled" and "CL-26-0001184" in b["answer"], A.memory.status()["backend"])
check("redis down: status reports fallback", A.memory.status()["backend"] == "in-process" and A.memory.status()["last_error"])
DOWN["on"] = False
print(f"\n{'all passed' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
