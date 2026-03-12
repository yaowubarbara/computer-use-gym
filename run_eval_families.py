"""
Computer Use Gym — Family-based Evaluation

Samples episodes from parameterized task families and runs them through
the browser agent. This replaces fixed tasks with generated ones.

Usage:
    python run_eval_families.py [difficulty] [n_episodes]
    python run_eval_families.py 2 5        # 5 medium episodes
    python run_eval_families.py all 3      # 3 per level (12 total)
"""
import asyncio
import json
import os
import sys
import time
import httpx

from agent import run_episode
from task_families import (
    CurriculumSampler,
    OrderPaymentFamily,
    OrderShippingFamily,
    OrderLifecycleFamily,
    OrderCancellationFamily,
    OrderRefundFamily,
)
from graders import grade_episode

SERVER_URL = os.environ.get("SERVER_URL", "http://localhost:8080")


async def setup_environment(orders: list, server_url: str = None):
    """Reset server state and load setup orders."""
    url = server_url or SERVER_URL
    async with httpx.AsyncClient(timeout=10) as client:
        # Reset
        await client.post(f"{url}/api/reset")

        # Create each order via API
        for order in orders:
            resp = await client.post(f"{url}/api/orders", json={
                "customer_name": order.get("customer", "Test Customer"),
                "product": order.get("product", "Widget"),
                "quantity": order.get("quantity", 1),
                "price": order.get("price", 9.99),
            })
            if resp.status_code == 200:
                created = resp.json()
                oid = created["id"]

                # Advance state if needed
                if order.get("status") in ("paid", "shipped", "delivered", "refunded"):
                    pm = order.get("payment_method", "card")
                    pm_map = {"Credit Card": "card", "Bank Transfer": "bank_transfer",
                              "PayPal": "paypal"}
                    await client.post(f"{url}/api/orders/{oid}/pay",
                                      json={"method": pm_map.get(pm, pm)})

                if order.get("status") in ("shipped", "delivered", "refunded"):
                    carrier = order.get("carrier", "standard")
                    carrier_map = {"Standard": "standard", "FedEx": "fedex",
                                   "UPS": "ups", "DHL": "dhl"}
                    await client.post(f"{url}/api/orders/{oid}/ship",
                                      json={"carrier": carrier_map.get(carrier, carrier)})

                if order.get("status") in ("delivered", "refunded"):
                    await client.post(f"{url}/api/orders/{oid}/deliver")

                if order.get("status") == "refunded":
                    await client.post(f"{url}/api/orders/{oid}/refund",
                                      json={"reason": "test"})

                # Update the order ID in the episode data so verifier can find it
                order["_actual_id"] = oid


async def run_family_episode(episode, run_id, server_url=None):
    """Run a single family-generated episode."""
    url = server_url or SERVER_URL
    save_dir = f"eval_results/family_{episode.family}_{run_id}"

    print(f"  Setting up: {len(episode.setup_data.get('orders', []))} orders")
    await setup_environment(episode.setup_data.get("orders", []), url)

    print(f"  Instruction: {episode.instruction[:70]}...")
    print(f"  Difficulty: {episode.difficulty}")

    t0 = time.time()
    try:
        result = await run_episode(
            episode.instruction,
            save_dir=save_dir,
            headless=True,
            server_url=url,
        )
    except Exception as e:
        print(f"  ERROR: {e}")
        result = {"trace": [], "steps": 0, "done": False, "final_state": None}

    elapsed = time.time() - t0

    # Verify
    passed = False
    if result.get("final_state"):
        try:
            passed = episode.verify(result["final_state"])
        except Exception:
            passed = False

    # Grade
    report = grade_episode(result.get("trace", []), passed)

    # Save result
    result_data = {
        "family": episode.family,
        "instruction": episode.instruction,
        "difficulty": episode.difficulty,
        "passed": passed,
        "steps": result.get("steps", 0),
        "elapsed": round(elapsed, 1),
        "failure_type": report.failure_type,
        "grade_details": report.details,
        "done": result.get("done", False),
    }

    os.makedirs(save_dir, exist_ok=True)
    with open(os.path.join(save_dir, "result.json"), "w") as f:
        json.dump(result_data, f, indent=2)

    status = "PASS" if passed else f"FAIL ({report.failure_type})"
    print(f"  → {status} ({result.get('steps', 0)} steps, {elapsed:.0f}s)")
    print(f"  Grade: {report.details}")
    return result_data


async def main():
    difficulty = sys.argv[1] if len(sys.argv) > 1 else "all"
    n_episodes = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    print("=" * 60)
    print(f"  Computer Use Gym — Family Evaluation")
    print(f"  Difficulty: {difficulty}, Episodes per level: {n_episodes}")
    print("=" * 60)

    if difficulty == "all":
        sampler = CurriculumSampler()
        episodes = sampler.sample_curriculum(n_per_level=n_episodes)
        print(f"\n  Curriculum: {len(episodes)} episodes across 4 levels\n")
    else:
        level = int(difficulty)
        sampler = CurriculumSampler(difficulty=level)
        episodes = sampler.sample(n=n_episodes)
        print(f"\n  Sampling {n_episodes} episodes at level {level}\n")

    results = []
    for i, episode in enumerate(episodes):
        print(f"\n[{i+1}/{len(episodes)}] {episode.family}")
        result = await run_family_episode(episode, f"ep{i:03d}")
        results.append(result)

    # Summary
    print("\n" + "=" * 60)
    print("  RESULTS SUMMARY")
    print("=" * 60)

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    print(f"  Total: {passed}/{total} ({100*passed/max(total,1):.0f}%)")

    # By family
    families = set(r["family"] for r in results)
    for fam in sorted(families):
        fam_results = [r for r in results if r["family"] == fam]
        fam_pass = sum(1 for r in fam_results if r["passed"])
        print(f"  {fam:25s} {fam_pass}/{len(fam_results)}")

    # By failure type
    failures = [r for r in results if not r["passed"]]
    if failures:
        print(f"\n  Failure breakdown:")
        from collections import Counter
        for ft, count in Counter(r["failure_type"] for r in failures).most_common():
            print(f"    {ft}: {count}")

    # Save summary
    summary_path = "eval_results/summary_families.json"
    with open(summary_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n  Summary saved to {summary_path}")


if __name__ == "__main__":
    asyncio.run(main())
