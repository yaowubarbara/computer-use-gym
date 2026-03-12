"""
Computer Use Gym — Evaluation Script
Runs fixed tasks through the browser agent and verifies results.
Includes 8 baseline tasks + 5 hard variants.
"""
import asyncio
import json
import os
import sys
import time
import httpx

from agent import run_episode

SERVER_URL = os.environ.get("SERVER_URL", "http://localhost:8080")

# ===== Task Definitions =====

BASELINE_TASKS = [
    {
        "id": "T1",
        "name": "Create Order",
        "setup": {"orders": []},
        "instruction": "Create a new order for customer 'Alice Martin', product 'Laptop', quantity 1, price $999.99.",
        "verify": lambda state: any(
            o["customer_name"] == "Alice Martin" and o["product"] == "Laptop"
            and o["status"] == "created" and o["quantity"] == 1
            for o in state["orders"].values()
        ),
    },
    {
        "id": "T2",
        "name": "Pay Order",
        "setup": {"orders": [
            {"id": "ORD-A001", "customer_name": "Bob Chen", "product": "Keyboard",
             "quantity": 2, "price": 49.99, "total": 99.98, "status": "created"},
        ]},
        "instruction": "Pay order ORD-A001 using Credit Card.",
        "verify": lambda state: state["orders"].get("ORD-A001", {}).get("status") == "paid"
            and state["orders"].get("ORD-A001", {}).get("payment_method") == "card",
    },
    {
        "id": "T3",
        "name": "Ship FedEx",
        "setup": {"orders": [
            {"id": "ORD-B002", "customer_name": "Claire Dubois", "product": "Monitor",
             "quantity": 1, "price": 399.99, "total": 399.99, "status": "paid",
             "payment_method": "card"},
        ]},
        "instruction": "Ship order ORD-B002 via FedEx.",
        "verify": lambda state: state["orders"].get("ORD-B002", {}).get("status") == "shipped"
            and state["orders"].get("ORD-B002", {}).get("carrier") == "fedex",
    },
    {
        "id": "T4",
        "name": "Create + Pay",
        "setup": {"orders": []},
        "instruction": "Create an order for 'David Kim', product 'Headphones', quantity 3, price $79.99. Then pay it with Bank Transfer.",
        "verify": lambda state: any(
            o["customer_name"] == "David Kim" and o["status"] == "paid"
            and o["payment_method"] == "bank_transfer"
            for o in state["orders"].values()
        ),
    },
    {
        "id": "T5",
        "name": "Cancel Order",
        "setup": {"orders": [
            {"id": "ORD-C003", "customer_name": "Emma Wilson", "product": "Mouse",
             "quantity": 1, "price": 29.99, "total": 29.99, "status": "created"},
        ]},
        "instruction": "Cancel order ORD-C003.",
        "verify": lambda state: state["orders"].get("ORD-C003", {}).get("status") == "cancelled",
    },
    {
        "id": "T6",
        "name": "Full Lifecycle",
        "setup": {"orders": []},
        "instruction": "Create order for 'François Petit', product 'SSD 1TB', quantity 2, price $89.99. Pay with Credit Card. Ship via Standard. Then mark as Delivered.",
        "verify": lambda state: any(
            o["customer_name"] == "François Petit" and o["status"] == "delivered"
            for o in state["orders"].values()
        ),
    },
    {
        "id": "T7",
        "name": "Refund",
        "setup": {"orders": [
            {"id": "ORD-D004", "customer_name": "Grace Liu", "product": "Webcam",
             "quantity": 1, "price": 59.99, "total": 59.99, "status": "delivered",
             "payment_method": "card", "carrier": "dhl"},
        ]},
        "instruction": "Refund order ORD-D004. Reason: 'Product defective'.",
        "verify": lambda state: state["orders"].get("ORD-D004", {}).get("status") == "refunded",
    },
    {
        "id": "T8",
        "name": "Multi-order Select",
        "setup": {"orders": [
            {"id": "ORD-E001", "customer_name": "Henri Bernard", "product": "Charger",
             "quantity": 1, "price": 24.99, "total": 24.99, "status": "paid",
             "payment_method": "card"},
            {"id": "ORD-E002", "customer_name": "Isabelle Wang", "product": "Phone Case",
             "quantity": 2, "price": 19.99, "total": 39.98, "status": "created"},
            {"id": "ORD-E003", "customer_name": "Jean Moreau", "product": "USB Cable",
             "quantity": 5, "price": 9.99, "total": 49.95, "status": "paid",
             "payment_method": "bank_transfer"},
        ]},
        "instruction": "Cancel order ORD-E002 (the one with status 'created').",
        "verify": lambda state: state["orders"].get("ORD-E002", {}).get("status") == "cancelled"
            and state["orders"].get("ORD-E001", {}).get("status") == "paid"
            and state["orders"].get("ORD-E003", {}).get("status") == "paid",
    },
]

HARD_TASKS = [
    {
        "id": "T3h",
        "name": "Ship UPS (4 orders)",
        "setup": {"orders": [
            {"id": "ORD-H001", "customer_name": "Alice Martin", "product": "Laptop",
             "quantity": 1, "price": 999.99, "total": 999.99, "status": "paid", "payment_method": "card"},
            {"id": "ORD-H002", "customer_name": "Bob Chen", "product": "Keyboard",
             "quantity": 2, "price": 49.99, "total": 99.98, "status": "shipped", "carrier": "dhl"},
            {"id": "ORD-H003", "customer_name": "Claire Dubois", "product": "Monitor",
             "quantity": 1, "price": 399.99, "total": 399.99, "status": "paid", "payment_method": "bank_transfer"},
            {"id": "ORD-H004", "customer_name": "David Kim", "product": "Mouse",
             "quantity": 3, "price": 29.99, "total": 89.97, "status": "created"},
        ]},
        "instruction": "Ship order ORD-H003 (Claire Dubois, Monitor) via UPS.",
        "verify": lambda state: state["orders"].get("ORD-H003", {}).get("status") == "shipped"
            and state["orders"].get("ORD-H003", {}).get("carrier") == "ups",
    },
    {
        "id": "T6h",
        "name": "Full Lifecycle (bank + FedEx)",
        "setup": {"orders": [
            {"id": "ORD-F001", "customer_name": "Kenji Tanaka", "product": "Tablet",
             "quantity": 1, "price": 449.99, "total": 449.99, "status": "delivered",
             "payment_method": "card", "carrier": "standard"},
        ]},
        "instruction": "Create order for 'Laura Schmidt', product 'RAM 16GB', quantity 4, price $54.99. Pay with Bank Transfer. Ship via FedEx. Mark as Delivered.",
        "verify": lambda state: any(
            o["customer_name"] == "Laura Schmidt" and o["status"] == "delivered"
            and o["payment_method"] == "bank_transfer" and o["carrier"] == "fedex"
            for o in state["orders"].values()
        ),
    },
    {
        "id": "T7h",
        "name": "Refund correct order (3 delivered)",
        "setup": {"orders": [
            {"id": "ORD-G001", "customer_name": "Alice Martin", "product": "Laptop",
             "quantity": 1, "price": 999.99, "total": 999.99, "status": "delivered",
             "payment_method": "card", "carrier": "fedex"},
            {"id": "ORD-G002", "customer_name": "Bob Chen", "product": "Keyboard",
             "quantity": 2, "price": 49.99, "total": 99.98, "status": "delivered",
             "payment_method": "bank_transfer", "carrier": "ups"},
            {"id": "ORD-G003", "customer_name": "Claire Dubois", "product": "Monitor",
             "quantity": 1, "price": 399.99, "total": 399.99, "status": "delivered",
             "payment_method": "card", "carrier": "dhl"},
        ]},
        "instruction": "Refund order ORD-G002 (Bob Chen, Keyboard). Reason: 'Wrong item received'.",
        "verify": lambda state: state["orders"].get("ORD-G002", {}).get("status") == "refunded"
            and state["orders"].get("ORD-G001", {}).get("status") == "delivered"
            and state["orders"].get("ORD-G003", {}).get("status") == "delivered",
    },
    {
        "id": "T8h",
        "name": "Pay unpaid >$100 (5 orders)",
        "setup": {"orders": [
            {"id": "ORD-I001", "customer_name": "Emma Wilson", "product": "Mouse",
             "quantity": 1, "price": 29.99, "total": 29.99, "status": "created"},
            {"id": "ORD-I002", "customer_name": "François Petit", "product": "SSD 1TB",
             "quantity": 2, "price": 89.99, "total": 179.98, "status": "created"},
            {"id": "ORD-I003", "customer_name": "Grace Liu", "product": "Charger",
             "quantity": 3, "price": 24.99, "total": 74.97, "status": "paid", "payment_method": "card"},
            {"id": "ORD-I004", "customer_name": "Henri Bernard", "product": "Webcam",
             "quantity": 1, "price": 59.99, "total": 59.99, "status": "created"},
            {"id": "ORD-I005", "customer_name": "Isabelle Wang", "product": "Headphones",
             "quantity": 2, "price": 79.99, "total": 159.98, "status": "created"},
        ]},
        "instruction": "Pay order ORD-I002 (François Petit, SSD 1TB, $179.98) with PayPal. It is the unpaid order over $100.",
        "verify": lambda state: state["orders"].get("ORD-I002", {}).get("status") == "paid"
            and state["orders"].get("ORD-I002", {}).get("payment_method") == "paypal",
    },
    {
        "id": "T9h",
        "name": "Create when similar exists",
        "setup": {"orders": [
            {"id": "ORD-J001", "customer_name": "Alice Martin", "product": "Laptop",
             "quantity": 1, "price": 999.99, "total": 999.99, "status": "paid", "payment_method": "card"},
        ]},
        "instruction": "Create a NEW order for 'Alice Martin', product 'Laptop', quantity 2, price $999.99. Do NOT modify the existing order.",
        "verify": lambda state: len([
            o for o in state["orders"].values()
            if o["customer_name"] == "Alice Martin" and o["product"] == "Laptop"
        ]) == 2,
    },
]


async def run_task(task: dict, run_id: int = 0, save_base: str = "eval_results"):
    """Run a single task: setup → agent → verify."""
    task_id = task["id"]
    save_dir = os.path.join(save_base, f"{task_id}_run{run_id}")

    # Setup
    httpx.post(f"{SERVER_URL}/api/reset", timeout=5)
    if task["setup"].get("orders"):
        httpx.post(f"{SERVER_URL}/api/setup", json=task["setup"], timeout=5)

    # Wait for setup to propagate
    await asyncio.sleep(0.5)

    # Run agent
    t0 = time.time()
    try:
        result = await run_episode(task["instruction"], save_dir=save_dir, server_url=SERVER_URL)
    except Exception as e:
        elapsed = time.time() - t0
        result_data = {
            "task_id": task_id, "task_name": task["name"],
            "instruction": task["instruction"], "passed": False,
            "steps": 0, "done_signal": False,
            "elapsed_seconds": round(elapsed, 1),
            "trace": [], "final_state": {}, "error": str(e),
        }
        os.makedirs(save_dir, exist_ok=True)
        with open(os.path.join(save_dir, "result.json"), "w") as f:
            json.dump(result_data, f, indent=2)
        return result_data
    elapsed = time.time() - t0

    # Verify
    state = result.get("final_state", {})
    passed = False
    try:
        passed = task["verify"](state) if state else False
    except Exception as e:
        print(f"  Verify error: {e}")

    # Save result
    result_data = {
        "task_id": task_id,
        "task_name": task["name"],
        "instruction": task["instruction"],
        "passed": passed,
        "steps": result["steps"],
        "done_signal": result["done"],
        "elapsed_seconds": round(elapsed, 1),
        "trace": result["trace"],
        "final_state": state,
    }
    os.makedirs(save_dir, exist_ok=True)
    with open(os.path.join(save_dir, "result.json"), "w") as f:
        json.dump(result_data, f, indent=2)

    return result_data


async def run_eval(task_set: str = "baseline", runs: int = 1):
    """Run full evaluation."""
    tasks = BASELINE_TASKS if task_set == "baseline" else HARD_TASKS
    all_results = []

    print(f"\n{'='*60}")
    print(f"  Computer Use Gym — {task_set.upper()} Evaluation")
    print(f"  Tasks: {len(tasks)}, Runs per task: {runs}")
    print(f"{'='*60}\n")

    for task in tasks:
        task_results = []
        for run_id in range(runs):
            print(f"[{task['id']}] {task['name']} (run {run_id})...", end=" ", flush=True)
            try:
                result = await run_task(task, run_id=run_id)
                status = "PASS" if result["passed"] else "FAIL"
                print(f"{status} ({result['steps']} steps, {result['elapsed_seconds']}s)")
                task_results.append(result)
            except Exception as e:
                print(f"ERROR: {e}")
                task_results.append({"task_id": task["id"], "passed": False, "error": str(e)})
        all_results.extend(task_results)

    # Summary
    print(f"\n{'='*60}")
    print(f"  RESULTS SUMMARY")
    print(f"{'='*60}")
    total = len(all_results)
    passed = sum(1 for r in all_results if r.get("passed"))
    print(f"  Total: {passed}/{total} ({100*passed/total:.0f}%)")
    print()
    for task in tasks:
        task_runs = [r for r in all_results if r.get("task_id") == task["id"]]
        p = sum(1 for r in task_runs if r.get("passed"))
        n = len(task_runs)
        steps_info = ", ".join(str(r.get("steps", "?")) for r in task_runs)
        print(f"  {task['id']:6s} {task['name']:30s} {p}/{n} (steps: {steps_info})")
    print()

    # Save summary
    summary_path = os.path.join("eval_results", f"summary_{task_set}.json")
    os.makedirs("eval_results", exist_ok=True)
    with open(summary_path, "w") as f:
        json.dump({
            "task_set": task_set,
            "total": total,
            "passed": passed,
            "rate": round(passed/total, 3) if total else 0,
            "results": all_results,
        }, f, indent=2)
    print(f"  Summary saved to {summary_path}")

    return all_results


if __name__ == "__main__":
    task_set = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    asyncio.run(run_eval(task_set, runs))
