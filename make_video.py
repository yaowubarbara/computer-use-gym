"""
Generate MP4 demo video from step screenshots.
Each frame shown for a short duration → looks like fast-forwarded agent.
Adds action overlay + step counter.
"""
import json
import os
import glob
import subprocess
from PIL import Image, ImageDraw, ImageFont


def make_video(result_dir, output_path, frame_duration_ms=800):
    """Create MP4 from screenshots with action overlay."""
    rpath = os.path.join(result_dir, "result.json")
    trace = None
    if os.path.exists(rpath):
        with open(rpath) as f:
            trace = json.load(f)

    screenshots = sorted(glob.glob(os.path.join(result_dir, "step_*.png")))
    if not screenshots:
        print(f"No screenshots in {result_dir}")
        return

    # Create temp frames dir
    tmp_dir = os.path.join(result_dir, "_tmp_frames")
    os.makedirs(tmp_dir, exist_ok=True)

    task_name = trace.get("task_name", "") if trace else ""
    instruction = trace.get("instruction", "")[:80] if trace else ""
    passed = trace.get("passed") if trace else None

    for i, ss_path in enumerate(screenshots):
        img = Image.open(ss_path).convert("RGB")
        draw = ImageDraw.Draw(img)

        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
            font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
        except Exception:
            font = ImageFont.load_default()
            font_sm = font

        # Get action text
        action_text = ""
        if trace and i < len(trace.get("trace", [])):
            step_data = trace["trace"][i]
            raw = step_data.get("action_raw", "")
            for line in raw.split("\n"):
                line = line.strip()
                if any(line.upper().startswith(a) for a in ["CLICK", "TYPE", "KEY", "SCROLL", "DONE"]):
                    action_text = line[:60]
                    break
            if not action_text:
                action_text = raw[:60]

            # Draw click indicator
            action = step_data.get("action", {})
            if action.get("type") == "CLICK":
                cx, cy = action.get("x", 0), action.get("y", 0)
                r = 14
                draw.ellipse([(cx-r, cy-r), (cx+r, cy+r)], outline="red", width=3)
                draw.ellipse([(cx-4, cy-4), (cx+4, cy+4)], fill="red")

        elif "final" in os.path.basename(ss_path) and trace:
            action_text = f"RESULT: {'PASS ✓' if passed else 'FAIL ✗'}"

        # Top banner (task info on first frame)
        if i == 0 and (task_name or instruction):
            draw.rectangle([(0, 0), (img.width, 50)], fill=(44, 62, 80))
            draw.text((10, 5), f"Task: {task_name}", fill="white", font=font)
            draw.text((10, 25), instruction, fill="#aaa", font=font_sm)

        # Bottom bar
        bar_h = 36
        draw.rectangle([(0, img.height - bar_h), (img.width, img.height)], fill=(0, 0, 0))
        step_label = f"Step {i}: {action_text}" if action_text else f"Step {i}"
        draw.text((10, img.height - bar_h + 8), step_label, fill="white", font=font)

        # Step counter top-right
        draw.rectangle([(img.width - 80, 0), (img.width, 28)], fill=(0, 0, 0, 180))
        total = len(screenshots)
        draw.text((img.width - 70, 5), f"{i+1}/{total}", fill="white", font=font)

        img.save(os.path.join(tmp_dir, f"frame_{i:04d}.png"))

    # Use ffmpeg to create video
    fps = 1000 / frame_duration_ms
    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-i", os.path.join(tmp_dir, "frame_%04d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        output_path
    ]
    subprocess.run(cmd, capture_output=True)

    # Cleanup
    for f in glob.glob(os.path.join(tmp_dir, "*.png")):
        os.remove(f)
    os.rmdir(tmp_dir)

    if os.path.exists(output_path):
        print(f"Video saved: {output_path} ({len(screenshots)} frames, {frame_duration_ms}ms each)")
    else:
        print(f"Failed to create {output_path}")


if __name__ == "__main__":
    os.makedirs("demos", exist_ok=True)

    # Success: T2 Pay (fast, clean)
    if os.path.exists("eval_results/T2_run0"):
        make_video("eval_results/T2_run0", "demos/demo_T2_success.mp4", frame_duration_ms=1200)

    # Success: T8h Hard compound constraint
    if os.path.exists("eval_results/T8h_run0"):
        make_video("eval_results/T8h_run0", "demos/demo_T8h_success.mp4", frame_duration_ms=1000)

    # Failure: T4 STUCK on form editing
    if os.path.exists("eval_results/T4_run0"):
        make_video("eval_results/T4_run0", "demos/demo_T4_fail.mp4", frame_duration_ms=600)

    # Failure: T3h Hard STUCK
    if os.path.exists("eval_results/T3h_run0"):
        make_video("eval_results/T3h_run0", "demos/demo_T3h_fail.mp4", frame_duration_ms=600)

    print("\nAll demo videos generated!")
