"""
Generate demo GIFs/videos from eval screenshots.
Adds action text overlay on each frame.
"""
import json
import os
import glob
from PIL import Image, ImageDraw, ImageFont

def load_trace(result_dir):
    """Load trace from result.json."""
    rpath = os.path.join(result_dir, "result.json")
    if os.path.exists(rpath):
        with open(rpath) as f:
            return json.load(f)
    return None

def make_demo_gif(result_dir, output_path, duration_ms=2000):
    """Create animated GIF from screenshots with action overlay."""
    trace = load_trace(result_dir)
    screenshots = sorted(glob.glob(os.path.join(result_dir, "step_*.png")))

    if not screenshots:
        print(f"No screenshots in {result_dir}")
        return

    frames = []
    for i, ss_path in enumerate(screenshots):
        img = Image.open(ss_path).convert("RGB")
        draw = ImageDraw.Draw(img)

        # Get action text for this step
        action_text = ""
        if trace and i < len(trace.get("trace", [])):
            step_data = trace["trace"][i]
            raw = step_data.get("action_raw", "")
            # Get first line that looks like an action
            for line in raw.split("\n"):
                line = line.strip()
                if any(line.upper().startswith(a) for a in ["CLICK", "TYPE", "KEY", "SCROLL", "DONE"]):
                    action_text = line[:60]
                    break
            if not action_text:
                action_text = raw[:60]
        elif "final" in os.path.basename(ss_path):
            if trace:
                action_text = f"RESULT: {'PASS' if trace.get('passed') else 'FAIL'}"

        # Draw click indicator (red circle at click coordinates)
        if trace and i < len(trace.get("trace", [])):
            step_data = trace["trace"][i]
            action = step_data.get("action", {})
            if action.get("type") == "CLICK":
                cx, cy = action.get("x", 0), action.get("y", 0)
                r = 12
                draw.ellipse([(cx-r, cy-r), (cx+r, cy+r)], outline="red", width=3)
                draw.ellipse([(cx-4, cy-4), (cx+4, cy+4)], fill="red")

        # Draw overlay bar at bottom
        bar_h = 40
        draw.rectangle([(0, img.height - bar_h), (img.width, img.height)], fill=(0, 0, 0, 200))

        # Step number + action
        step_label = f"Step {i}: {action_text}" if action_text else f"Step {i}"
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
        except Exception:
            font = ImageFont.load_default()

        draw.text((10, img.height - bar_h + 10), step_label, fill="white", font=font)

        # Task name in top-left
        if trace and i == 0:
            task_name = trace.get("task_name", "")
            instruction = trace.get("instruction", "")[:80]
            draw.rectangle([(0, 0), (img.width, 50)], fill=(44, 62, 80))
            draw.text((10, 5), f"Task: {task_name}", fill="white", font=font)
            draw.text((10, 25), instruction, fill="#aaa", font=font)

        frames.append(img)

    if frames:
        # Save as GIF
        frames[0].save(
            output_path,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
        )
        print(f"Saved {output_path} ({len(frames)} frames, {duration_ms}ms each)")


if __name__ == "__main__":
    os.makedirs("demos", exist_ok=True)

    # Success demo: T2 Pay Order (3 steps, clean)
    if os.path.exists("eval_results/T2_run0"):
        make_demo_gif("eval_results/T2_run0", "demos/success_T2_pay.gif", duration_ms=2500)

    # Success demo: T5 Cancel (3 steps)
    if os.path.exists("eval_results/T5_run0"):
        make_demo_gif("eval_results/T5_run0", "demos/success_T5_cancel.gif", duration_ms=2500)

    # Success demo: T7 Refund (4 steps)
    if os.path.exists("eval_results/T7_run0"):
        make_demo_gif("eval_results/T7_run0", "demos/success_T7_refund.gif", duration_ms=2500)

    # Success demo: T8 Multi-order (3 steps)
    if os.path.exists("eval_results/T8_run0"):
        make_demo_gif("eval_results/T8_run0", "demos/success_T8_multiorder.gif", duration_ms=2500)

    # Failure demo: T4 Create+Pay (STUCK)
    if os.path.exists("eval_results/T4_run0"):
        make_demo_gif("eval_results/T4_run0", "demos/fail_T4_stuck.gif", duration_ms=1500)

    # Hard failure: T3h Ship UPS
    if os.path.exists("eval_results/T3h_run0"):
        make_demo_gif("eval_results/T3h_run0", "demos/fail_T3h_hard.gif", duration_ms=1500)

    # Hard success: T8h Pay >$100 (compound constraint)
    if os.path.exists("eval_results/T8h_run0"):
        make_demo_gif("eval_results/T8h_run0", "demos/success_T8h_hard.gif", duration_ms=2500)

    print("\nAll demos generated in demos/")
