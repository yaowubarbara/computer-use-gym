# Computer Use Gym — Calibration Report

## Architecture
```
Task Description → Browser (Playwright headless 1024×768)
                    ↓ screenshot (base64 PNG)
              Claude Sonnet Vision API (/v1/chat/completions)
                    ↓ action: CLICK x y / TYPE text / KEY name / SCROLL / DONE
              Playwright executes action
                    ↓ repeat (max 20 steps)
              Verifier reads GET /api/state → binary PASS/FAIL
```

- Agent can ONLY interact through browser UI (screenshots + mouse/keyboard)
- Business API used only for environment setup and verification
- This mirrors real computer-use RL environment architecture

## Baseline Results (8 tasks × 1 run)

| Task | Description | Steps | Result | Time |
|------|------------|-------|--------|------|
| T1 | Create order (default form values) | 5 | **PASS** | 156s |
| T2 | Pay existing order (Credit Card) | 3 | **PASS** | 99s |
| T3 | Ship existing order (FedEx) | 14 | **PASS** | 976s |
| T4 | Create + Pay (non-default values) | 20 | **FAIL** (STUCK) | 2299s |
| T5 | Cancel existing order | 3 | **PASS** | 81s |
| T6 | Full lifecycle (create→pay→ship→deliver) | 20 | **FAIL** (STUCK) | 1954s |
| T7 | Refund delivered order | 4 | **PASS** | 116s |
| T8 | Cancel correct order among 3 | 3 | **PASS** | 69s |

**Overall: 6/8 (75%)**

## Hard Variant Results (5 tasks × 1 run)

| Task | Description | Steps | Result | Time |
|------|------------|-------|--------|------|
| T3h | Ship correct order among 4 (UPS) | 20 | **FAIL** (STUCK) | 1901s |
| T6h | Full lifecycle (Bank Transfer + FedEx) | 20 | **FAIL** (STUCK) | 2490s |
| T7h | Refund correct among 3 delivered | 0 | **FAIL** (ERROR) | 3241s |
| T8h | Pay unpaid >$100 among 5 orders | 8 | **PASS** | 514s |
| T9h | Create new when similar exists | 0 | **FAIL** (ERROR) | 2093s |

**Overall: 1/5 (20%)**

## Combined Difficulty Gradient

| Difficulty | Tasks | Pass Rate | Key Challenge |
|-----------|-------|-----------|---------------|
| Easy (single action) | T1, T2, T5 | **3/3 (100%)** | None — default values work |
| Medium (action + selection) | T3, T7, T8 | **3/3 (100%)** | Radio selection, row selection |
| Hard (compound constraint) | T8h | **1/1 (100%)** | Read table + filter by 2 conditions |
| Hard (multi-step + form edit) | T4, T6 | **0/2 (0%)** | Must clear & retype form fields |
| Very Hard (multi-order + multi-phase) | T3h, T6h, T7h, T9h | **0/4 (0%)** | Correct row + non-default + multi-step |

## Key Findings

### 1. Form Field Editing is the Primary Difficulty Knob
Tasks that require changing pre-filled form values (T4, T6) consistently STUCK the agent.
The agent struggles to: click input → select all → delete → type new value.

### 2. Radio Button Selection is Solvable but Costly
Switching from default radio (e.g., Standard → FedEx) works but takes many extra steps.
T3 (Ship FedEx) passed but needed 14 steps vs. 3 for simpler tasks.

### 3. Multi-Order Row Selection Works
T8 (select correct order from 3) passed in just 3 steps — the agent reads the table well.

### 4. Compound Constraints are Solvable
T8h (find unpaid order >$100 among 5) PASSED in 8 steps. The agent can read a table,
apply multiple filter criteria, and select the correct row. This suggests constraint
complexity alone is not the bottleneck — it's the UI manipulation that follows.

### 5. The Calibration Sweet Spot
- **Too easy**: Single-action tasks with default values (100%)
- **Sweet spot**: Compound constraints + row selection (100%, but more steps)
- **RL-trainable zone**: Multi-order + non-default radio (0-20%)
- **Too hard**: Multi-phase workflows requiring form editing (0%)

## Known Failure Modes
1. **STUCK** — Agent repeatedly attempts same action coordinates
2. **Premature DONE** — Agent declares completion before task is finished
3. **Grounding error** — Agent clicks wrong element due to coordinate estimation

## Technical Notes
- HTML uses radio buttons (not `<select>` dropdowns) — native dropdowns don't render in headless Chromium
- Each API call takes ~30s (conversation context grows with steps)
- Image stripping optimization: only latest screenshot sent as image, older turns as text-only

## Summary

| Suite | Pass Rate | Notes |
|-------|-----------|-------|
| Baseline (8 tasks) | **6/8 (75%)** | Easy/medium tasks reliable |
| Hard (5 tasks) | **1/5 (20%)** | Only compound-constraint task passed |
| **Combined** | **7/13 (54%)** | Clear difficulty gradient confirmed |
