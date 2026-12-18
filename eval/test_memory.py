"""Conversation-memory tests: follow-ups carry the right context, and only for the same person.

    python eval/test_memory.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.pop("TYPESAFE_API_KEY", None)  # deterministic run
from assistant import Assistant  # noqa: E402

A = Assistant(os.path.join(ROOT, "data"))
EXEC = {"id": "ST-003", "role": "claims_executive"}
fails = 0


def check(name, turns):
    """turns: list of (user, conversation_id, question, expected value or callable)."""
    global fails
    for user, conv, q, want in turns:
        r = A.ask(q, user, conv)
        ok = want(r) if callable(want) else str(r["value"]).lower() == str(want).lower()
        fails += not ok
        print(f"{'OK ' if ok else 'XX '} {name:<28} {q[:62]:<62} -> value={r['value']!r} refused={r['refused']} carried={r['debug']['carried']}")


check("E6 elliptical follow-up", [
    (EXEC, "m1", "For private car policies that start on or after 1 January 2027, what depreciation will apply to plastic parts?", "35%"),
    (EXEC, "m1", "And on a policy that starts today?", "40%")])
check("F3 'it' = the garage", [
    (EXEC, "m2", "Could a customer get cashless repair at garage G-185 on 20 August 2026?", "no"),
    (EXEC, "m2", "Is it a cashless network garage today?", "yes")])
check("E1 claim carried, no pronoun", [
    (EXEC, "m3", "Work out the payable amount on claim CL-26-0003895 under the policy terms.", lambda r: r["value"] == 109200),
    (EXEC, "m3", "Who is the approver?", "Claims Manager")])
check("D6 customer follow-up", [
    ({"id": "CU-12225", "role": "customer"}, "m4", "What is the status of my claim CL-26-0001847?", "surveyed"),
    ({"id": "CU-12225", "role": "customer"}, "m4", "And how much will it pay once it is approved?", lambda r: r["value"] == 19940)])
check("E9 'it' after a chat question", [
    (EXEC, "m5", "According to the customer's chat message, at what time did the loss on claim CL-26-0001886 happen?", "11:40 pm"),
    (EXEC, "m5", "Does it need a physical survey?", "yes")])
check("same conv id, other user", [
    ({"id": "CU-12225", "role": "customer"}, "shared", "What is the status of my claim CL-26-0001847?", "surveyed"),
    ({"id": "CU-10625", "role": "customer"}, "shared", "And how much will it pay?", lambda r: "CL-26-0001847" not in r["answer"])])
check("new topic is not a follow-up", [
    (EXEC, "m6", "What is the status of claim CL-26-0001184?", "settled"),
    (EXEC, "m6", "How many claims are currently waiting for a Claims Manager?", "70")])
check("no conversation id, no memory", [
    (EXEC, None, "What is the status of claim CL-26-0001184?", "settled"),
    (EXEC, None, "And who approved it?", lambda r: "CL-26-0001184" not in r["answer"])])
print(f"\n{'all passed' if not fails else f'{fails} failed'}")
