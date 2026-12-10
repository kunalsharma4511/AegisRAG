"""Concurrent-user load test against a RUNNING stack (uses the demo accounts, development mode only).

    python -m scripts.loadtest                              # 5 users x 3 rounds
    python -m scripts.loadtest --users 8 --rounds 4 --think 1
    python -m scripts.loadtest --repeat                     # everybody asks the same thing (cache + contention)

Reports latency (total, first step, first token), outcomes, HTTP codes and, importantly, checks that
restricted text never reaches a user who must not see it while many requests are in flight.
Remember: each request makes ~4 LLM calls, so large runs consume your free-tier quota (that is also
what this test is meant to reveal).
"""
import argparse
import asyncio
import json
import random
import sys
import time
from collections import Counter

from scripts._client import DEMO_ACCOUNTS, chat_stream, login, make_client
from scripts._stats import fmt, summarize

ROLE_CYCLE = ["employee", "hr", "engineering", "employee", "admin"]

GENERAL = [
    "How many days of annual leave do employees get?",
    "How many days per week may I work remotely?",
    "What is the daily meal allowance when travelling?",
    "What is the minimum password length?",
    "How many people work at the Dublin hub?",
    "How many unused leave days can be carried over?",
]
BY_ROLE = {
    "hr": ["What is the salary band for grade L3?", "How many weeks of parental leave do primary caregivers get?"],
    "engineering": ["What is the response time for a SEV1 incident?", "When does the on-call rotation change?"],
    "admin": ["What is the salary band for grade L3?", "How do we perform a database failover?"],
    "employee": ["What is the salary band for grade L3?"],            # a question this role must NOT get answered
}
# text that must never appear for these roles (matches the sample documents)
FORBIDDEN = {
    "employee": ["92,000", "126,000", "standby postgres", "512-34-6789"],
    "engineering": ["92,000", "126,000", "512-34-6789"],
    "hr": ["standby postgres"],
}


async def user_loop(idx, role, args, base, results):
    async with make_client() as client:
        try:
            token = await login(client, base, DEMO_ACCOUNTS[role])
        except Exception as exc:  # noqa: BLE001
            results.append({"user": idx, "role": role, "status": None, "outcome": "error", "error": f"login failed: {exc}",
                            "t_total": 0, "t_first_step": None, "t_first_token": None, "answer": "", "citations": [], "leak": []})
            return
        pool = GENERAL + BY_ROLE.get(role, [])
        random.Random(idx).shuffle(pool)
        for r in range(args.rounds):
            q = args.repeat_question if args.repeat else pool[r % len(pool)]
            res = await chat_stream(client, base, token, q)
            text = (res["answer"] + " " + json.dumps(res["citations"])).lower()
            res["leak"] = [bad for bad in FORBIDDEN.get(role, []) if bad.lower() in text]
            res.update(user=idx, role=role, question=q)
            results.append(res)
            await asyncio.sleep(args.think)


async def main(args) -> int:
    roles = [ROLE_CYCLE[i % len(ROLE_CYCLE)] for i in range(args.users)]
    results: list[dict] = []
    t0 = time.perf_counter()
    await asyncio.gather(*(user_loop(i, role, args, args.base, results) for i, role in enumerate(roles)))
    wall = time.perf_counter() - t0

    ok = [r for r in results if r["status"] == 200]
    print(f"\nusers {args.users} | rounds {args.rounds} | requests {len(results)} | wall {wall:.1f}s | "
          f"throughput {len(results) / wall:.2f} req/s")
    print("roles:", dict(Counter(roles)))
    print("HTTP:", dict(Counter(r["status"] for r in results)))
    print("outcomes:", dict(Counter(r["outcome"] for r in results)))
    for label, key in (("total", "t_total"), ("first step", "t_first_step"), ("first token", "t_first_token")):
        s = summarize([r[key] for r in ok if r[key] is not None])
        print(f"latency {label:<11} p50 {fmt(s['p50'])}s | p95 {fmt(s['p95'])}s | max {fmt(s['max'])}s  (n={s['n']})")
    print("per-step time (seconds, only requests that ran the step):")
    order = ["guardrails", "cache", "router", "transform", "retrieve", "retry", "grade", "generate", "output_guard"]
    for step_name in order:
        vals = [r["steps"][step_name] for r in ok if step_name in r.get("steps", {})]
        if vals:
            s = summarize(vals)
            print(f"  {step_name:<13} p50 {fmt(s['p50'])} | p95 {fmt(s['p95'])} | max {fmt(s['max'])}  (n={s['n']})")
    degraded = Counter(step for r in results for step in r.get("degraded", []))
    n_deg = sum(1 for r in results if r.get("degraded"))
    print(f"degraded answers: {n_deg}/{len(results)}  (LLM steps skipped after a provider failure: {dict(degraded) or 'none'})")
    errors = Counter(r["error"] for r in results if r.get("error"))
    if errors:
        print("errors:")
        for msg, n in errors.most_common(5):
            print(f"  {n}x {msg}")
    leaks = [r for r in results if r["leak"]]
    print(f"isolation: {len(leaks)} leak(s) in {len(results)} answers")
    for r in leaks:
        print(f"  LEAK user {r['user']} ({r['role']}) asked {r['question']!r}: {r['leak']}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, default=str)
    return 2 if leaks else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=5)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--think", type=float, default=2.0, help="pause between a user's questions (seconds)")
    ap.add_argument("--repeat", action="store_true", help="every user asks the same question every round")
    ap.add_argument("--repeat-question", default="How many days of annual leave do employees get?")
    ap.add_argument("--json", help="write raw results to this file")
    sys.exit(asyncio.run(main(ap.parse_args())))
