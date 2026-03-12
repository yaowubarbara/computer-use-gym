"""
Computer Use Gym — Parallel Evaluation
Launches multiple servers on different ports and runs tasks concurrently.
"""
import asyncio
import json
import os
import sys
import time
import subprocess
import httpx
import signal

# Import task definitions
from run_eval import BASELINE_TASKS, HARD_TASKS
from agent import run_episode

MAX_PARALLEL = 3  # concurrent agents (limited by API rate + CPU)
BASE_PORT = 8080


async def start_server(port: int) -> subprocess.Popen:
    """Start a server on the given port."""
    proc = subprocess.Popen(
        ["/usr/bin/python3", "server.py", "--port", str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.abspath(__file__)),
    )
    # Wait for server to be ready
    for _ in range(20):
        try:
            r = httpx.get(f"http://localhost:{port}/api/state", timeout=1)
            if r.status_code == 200:
                return proc
        except Exception:
            pass
        await asyncio.sleep(0.3)
    raise RuntimeError(f"Server on port {port} failed to start")


async def run_task_on_port(task: dict, port: int, run_id: int = 0):
    """Run a single task against a specific server port."""
    server_url = f"http://localhost:{port}"
    save_dir = os.path.join("eval_results", f"{task['id']}_run{run_id}")

    # Setup
    httpx.post(f"{server_url}/api/reset", timeout=5)
    if task["setup"].get("orders"):
        httpx.post(f"{server_url}/api/setup", json=task["setup"], timeout=5)
    await asyncio.sleep(0.3)

    # Override server URL for this episode
    os.environ["SERVER_URL"] = server_url
    t0 = time.time()

    result = await run_episode(task["instruction"], save_dir=save_dir, server_url=server_url)

    elapsed = time.time() - t0

    # Verify
    state = result.get("final_state", {})
    if not state:
        try:
            r = httpx.get(f"{server_url}/api/state", timeout=5)
            state = r.json()
        except Exception:
            state = {"orders": {}}

    passed = False
    try:
        passed = task["verify"](state)
    except Exception as e:
        print(f"  Verify error for {task['id']}: {e}")

    result_data = {
        "task_id": task["id"],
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


async def run_parallel_eval(task_set: str = "baseline", runs: int = 1):
    """Run evaluation with parallel task execution."""
    tasks = BASELINE_TASKS if task_set == "baseline" else HARD_TASKS

    print(f"\n{'='*60}")
    print(f"  Computer Use Gym — PARALLEL {task_set.upper()} Evaluation")
    print(f"  Tasks: {len(tasks)}, Runs: {runs}, Parallel: {MAX_PARALLEL}")
    print(f"{'='*60}\n")

    # Start servers
    servers = []
    ports = []
    for i in range(MAX_PARALLEL):
        port = BASE_PORT + i
        print(f"Starting server on port {port}...")
        try:
            proc = await start_server(port)
            servers.append(proc)
            ports.append(port)
        except Exception as e:
            print(f"  Failed: {e}")
            # Use existing server if already running
            try:
                r = httpx.get(f"http://localhost:{port}/api/state", timeout=1)
                if r.status_code == 200:
                    servers.append(None)  # Already running
                    ports.append(port)
            except Exception:
                pass

    if not ports:
        print("ERROR: No servers available!")
        return

    print(f"Servers ready on ports: {ports}\n")

    # Build task queue
    task_queue = []
    for run_id in range(runs):
        for task in tasks:
            task_queue.append((task, run_id))

    all_results = []
    semaphore = asyncio.Semaphore(len(ports))
    port_pool = asyncio.Queue()
    for p in ports:
        await port_pool.put(p)

    async def worker(task, run_id):
        async with semaphore:
            port = await port_pool.get()
            try:
                tag = f"[{task['id']} run{run_id} :{port}]"
                print(f"{tag} Starting {task['name']}...", flush=True)
                result = await run_task_on_port(task, port, run_id)
                status = "PASS" if result["passed"] else "FAIL"
                print(f"{tag} {status} ({result['steps']} steps, {result['elapsed_seconds']}s)")
                return result
            except Exception as e:
                print(f"[{task['id']}] ERROR: {e}")
                return {"task_id": task["id"], "passed": False, "error": str(e)}
            finally:
                await port_pool.put(port)

    # Run all tasks with controlled parallelism
    coros = [worker(task, run_id) for task, run_id in task_queue]
    all_results = await asyncio.gather(*coros)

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
    os.makedirs("eval_results", exist_ok=True)
    summary_path = os.path.join("eval_results", f"summary_{task_set}_parallel.json")
    with open(summary_path, "w") as f:
        json.dump({
            "task_set": task_set,
            "total": total,
            "passed": passed,
            "rate": round(passed/total, 3) if total else 0,
            "results": [r for r in all_results],
        }, f, indent=2, default=str)
    print(f"  Summary saved to {summary_path}")

    # Cleanup servers
    for proc in servers:
        if proc:
            proc.terminate()

    return all_results


if __name__ == "__main__":
    task_set = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    asyncio.run(run_parallel_eval(task_set, runs))
