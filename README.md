# Computer Use Gym

A browser-based environment for training and evaluating computer-use AI agents. The agent interacts with a web UI through screenshots and mouse/keyboard actions, verified by binary PASS/FAIL grading.

## Architecture

```
Task Description → Browser (Playwright headless 1024×768)
                    ↓ screenshot (base64 PNG)
              Claude Sonnet Vision API
                    ↓ action: CLICK x y / TYPE text / KEY name / SCROLL / DONE
              Playwright executes action
                    ↓ repeat (max 20 steps)
              Verifier reads GET /api/state → binary PASS/FAIL
```

- Agent can **only** interact through browser UI (screenshots + mouse/keyboard)
- Business API used only for environment setup and verification
- Mirrors real computer-use RL environment architecture

## Quick Start

```bash
# Start the order management server
python server.py --port 8080

# Run a single task
python agent.py "Pay order #1 using Credit Card" output_dir --headful

# Run full evaluation suite (8 baseline + 5 hard)
python run_eval.py baseline 1
python run_eval.py hard 1

# Sample from task families
python task_families.py
```

## Key Files

| File | Purpose |
|------|---------|
| `server.py` | FastAPI server + admin panel HTML |
| `agent.py` | Vision agent (screenshot → LLM → action → execute) |
| `task_families.py` | Parameterized task generators with difficulty knobs |
| `graders.py` | Reusable grading components (STUCK, PREMATURE_DONE, etc.) |
| `run_eval.py` | Evaluation harness (8 baseline + 5 hard tasks) |
| `CALIBRATION_REPORT.md` | Full calibration results and analysis |

## Task Families

Five parameterized families that generate unique episodes on each sample:

| Family | Difficulty Knobs |
|--------|-----------------|
| `OrderPaymentFamily` | n_orders, payment_method, distractor_ratio, amount_filter |
| `OrderShippingFamily` | n_orders, carrier, distractor_ratio |
| `OrderLifecycleFamily` | phases, custom_values, payment_method, carrier |
| `OrderCancellationFamily` | n_orders, target_status |
| `OrderRefundFamily` | n_orders, n_delivered |

```python
from task_families import OrderPaymentFamily, CurriculumSampler

# Sample a single hard episode
family = OrderPaymentFamily(n_orders=5, payment_method="random",
                            distractor_ratio=0.6, amount_filter=">100")
episode = family.sample()  # Unique each time

# Sample a full curriculum (20 episodes across 4 difficulty levels)
sampler = CurriculumSampler()
curriculum = sampler.sample_curriculum(n_per_level=5)
```

## Calibration Results

| Suite | Pass Rate | Key Finding |
|-------|-----------|-------------|
| Baseline (8 tasks) | **6/8 (75%)** | Single-action + selection tasks reliable |
| Hard (5 tasks) | **1/5 (20%)** | Only compound-constraint task passed |
| **Combined** | **7/13 (54%)** | Clear difficulty gradient confirmed |

### Difficulty Gradient

| Level | Pass Rate | Challenge |
|-------|-----------|-----------|
| Easy (single action, defaults) | 100% | None |
| Medium (radio + row selection) | 100% | Non-default selection |
| Hard (compound constraint) | 100% | Table reading + filtering |
| Hard (multi-step + form edit) | 0% | Clear & retype form fields |
| Very Hard (multi-order + multi-phase) | 0% | Correct row + multi-step |

### Failure Taxonomy

| Type | Description | Frequency |
|------|-------------|-----------|
| **STUCK** | Agent repeats same action coordinates | Most common |
| **PREMATURE_DONE** | Agent declares done before completion | Occasional |
| **GROUNDING_ERROR** | Agent clicks wrong UI element | Rare |

## Design Decisions

1. **Radio buttons instead of `<select>` dropdowns** — Native dropdowns don't render in headless Chromium's coordinate space. Radio buttons are fully grounded in the DOM.

2. **Image stripping optimization** — Only the latest screenshot is sent as an image; older turns are text-only. This prevents context window overflow while preserving action history.

3. **Binary verification** — Verifier checks API state, not UI state. This decouples grading from rendering, making verification deterministic.
