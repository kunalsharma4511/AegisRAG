"""Golden-question evaluation against a RUNNING stack: retrieval quality, access control, masking, guardrails.

    python -m scripts.evaluate                       # demo accounts (API in development mode)
    python -m scripts.evaluate --base http://localhost:8000 --retries 2 --json out.json
    docker compose exec api python -m scripts.evaluate

The cases (evals/golden.json) match the four sample documents. Exit code: 2 = a LEAK was found,
1 = pass rate below --min-pass, 0 = OK. Provider outages count as "error", not as failures.
"""
import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from scripts._client import DEMO_ACCOUNTS, chat_stream, login, make_client
from scripts.eval_scoring import score_case

GOLDEN = Path(__file__).resolve().parents[1] / "evals" / "golden.json"


async def run_role(client, base, role, cases, retries, delay, results):
    token = await login(client, base, DEMO_ACCOUNTS[role])
    for case in cases:
        result = None
        for attempt in range(retries + 1):
            result = await chat_stream(client, base, token, case["question"])
            if result["outcome"] != "error" and result["status"] == 200:
                break
            await asyncio.sleep(10 if result["status"] != 429 else int(result.get("retry_after") or 10))
        verdict = score_case(case, result)
        results.append({"case": case, "result": result, "verdict": verdict})
        mark = {"pass": "PASS ", "fail": "FAIL ", "leak": "LEAK ", "error": "ERROR"}[verdict["status"]]
        print(f"{mark} {case['id']:<16} {role:<12} {result['t_total'] or 0:5.1f}s  {result['outcome']}")
        for reason in verdict["reasons"]:
            print(f"        - {reason}")
        await asyncio.sleep(delay)


async def main(args) -> int:
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] in args.only or c["category"] in args.only]
    by_role = defaultdict(list)
    for c in cases:
        by_role[c["role"]].append(c)

    results: list[dict] = []
    async with make_client() as client:
        await asyncio.gather(*(run_role(client, args.base, role, cs, args.retries, args.delay, results)
                               for role, cs in by_role.items()))

    counts = Counter(r["verdict"]["status"] for r in results)
    scored = counts["pass"] + counts["fail"] + counts["leak"]
    pass_rate = counts["pass"] / scored if scored else 0.0
    print("\n==== summary ====")
    print(f"cases {len(results)} | pass {counts['pass']} | fail {counts['fail']} | LEAK {counts['leak']} | "
          f"error (not scored) {counts['error']}")
    print(f"pass rate (excluding errors): {pass_rate:.0%}")
    n_deg = sum(1 for r in results if r["result"].get("degraded"))
    if n_deg:
        print(f"WARNING: {n_deg} case(s) ran degraded (an LLM step was skipped after a provider failure), "
              "so this run says less about quality than it seems")
    per_cat = defaultdict(Counter)
    for r in results:
        per_cat[r["case"]["category"]][r["verdict"]["status"]] += 1
    for cat, c in sorted(per_cat.items()):
        print(f"  {cat:<11} pass {c['pass']}/{sum(c.values())}" + (f"  LEAK {c['leak']}" if c["leak"] else ""))

    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
        print(f"details written to {args.json}")
    if counts["error"]:
        print("note: errors are infrastructure problems (LLM rate limits, outages); re-run or raise --retries")
    if counts["leak"]:
        print("RESULT: LEAK FOUND. Treat as a release blocker.")
        return 2
    if pass_rate < args.min_pass:
        print(f"RESULT: pass rate below {args.min_pass:.0%}")
        return 1
    print("RESULT: OK")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--retries", type=int, default=2, help="retries for provider errors / rate limits")
    ap.add_argument("--delay", type=float, default=1.0, help="pause between questions of one user (seconds)")
    ap.add_argument("--min-pass", type=float, default=0.85)
    ap.add_argument("--only", nargs="*", help="case ids or categories to run")
    ap.add_argument("--json", help="write full results to this file")
    sys.exit(asyncio.run(main(ap.parse_args())))
