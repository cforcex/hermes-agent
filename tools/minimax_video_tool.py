#!/usr/bin/env python3
"""MiniMax Video Generation tool for Hermes Agent.

Calls MiniMax API directly for text-to-video and image-to-video generation.
Uses async pattern: create task → poll status → download result.

Endpoints:
  POST /v1/video_generation    — create video generation task
  GET  /v1/query/video_generation — poll task status
  GET  /v1/files/retrieve      — download generated file

Models:
  MiniMax-Hailuo-2.3      — latest, best quality
  MiniMax-Hailuo-2.3-Fast — faster, good for image-to-video
  MiniMax-Hailuo-02       — 1080p, up to 10s

Auth: MINIMAX_API_KEY from ~/.hermes/.env
"""

import json
import os
import subprocess
import time

# ── API config ────────────────────────────────────────────────────────
API_HOST = "https://api.minimaxi.com"
VIDEO_CREATE = "/v1/video_generation"
VIDEO_QUERY = "/v1/query/video_generation"
FILE_RETRIEVE = "/v1/files/retrieve"

DEFAULT_MODEL = "MiniMax-Hailuo-2.3"
DEFAULT_DURATION = 5  # seconds
MAX_POLL_ATTEMPTS = 60
POLL_INTERVAL = 10  # seconds

# ── Tool schema ────────────────────────────────────────────────────────
VIDEO_TOOL_SCHEMA = {
    "name": "minimax_video_generate",
    "description": (
        "Generate video from text prompt or reference image using MiniMax API. "
        "Supports text-to-video (t2v) and image-to-video (i2v). "
        "This is asynchronous — the tool creates a task, polls until completion, "
        "then downloads the result to a local file. "
        "Choose --fast model for quick previews, default model for best quality. "
        "Costs tokens from your Token Plan quota."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Text description of the video to generate (required for t2v).",
            },
            "image_url": {
                "type": "string",
                "description": "URL or local path of a reference image (for i2v mode). When provided, the video is generated from this image with motion guided by the prompt.",
            },
            "model": {
                "type": "string",
                "enum": [
                    "MiniMax-Hailuo-2.3",
                    "MiniMax-Hailuo-2.3-Fast",
                    "MiniMax-Hailuo-02",
                ],
                "description": "Model to use. MiniMax-Hailuo-2.3 = best quality. MiniMax-Hailuo-2.3-Fast = faster. MiniMax-Hailuo-02 = 1080p up to 10s.",
                "default": "MiniMax-Hailuo-2.3",
            },
            "duration": {
                "type": "integer",
                "description": "Video duration in seconds (max 6 for 2.3, max 10 for Hailuo-02). Default: 5.",
                "default": 5,
                "minimum": 1,
                "maximum": 10,
            },
        },
        "required": ["prompt"],
    },
}


def _load_api_key() -> str:
    """Load MINIMAX_API_KEY from env or .env file."""
    key = os.environ.get("MINIMAX_API_KEY", "")
    if key:
        return key
    env_path = os.path.expanduser("~/.hermes/.env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k == "MINIMAX_API_KEY":
                    return v
    return ""


def _api_post(endpoint: str, payload: dict, timeout: int = 60) -> dict:
    """Make a POST request to the MiniMax API."""
    api_key = _load_api_key()
    if not api_key:
        return {"error": "MINIMAX_API_KEY not set in ~/.hermes/.env"}

    result = subprocess.run(
        [
            "curl", "-s", "--http1.1",
            "-X", "POST", f"{API_HOST}{endpoint}",
            "-H", f"Authorization: Bearer {api_key}",
            "-H", "Content-Type: application/json",
            "--max-time", str(timeout),
            "-d", json.dumps(payload),
        ],
        capture_output=True, text=True, timeout=timeout + 5,
    )

    if result.returncode != 0:
        return {"error": f"curl failed: {result.stderr}"}

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"error": f"Invalid JSON response: {result.stdout[:500]}"}


def _api_get(endpoint: str, timeout: int = 30) -> dict:
    """Make a GET request to the MiniMax API."""
    api_key = _load_api_key()
    if not api_key:
        return {"error": "MINIMAX_API_KEY not set in ~/.hermes/.env"}

    result = subprocess.run(
        [
            "curl", "-s", "--http1.1",
            "-X", "GET", f"{API_HOST}{endpoint}",
            "-H", f"Authorization: Bearer {api_key}",
            "--max-time", str(timeout),
        ],
        capture_output=True, text=True, timeout=timeout + 5,
    )

    if result.returncode != 0:
        return {"error": f"curl failed: {result.stderr}"}

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"error": f"Invalid JSON response: {result.stdout[:500]}"}


def _download_file(url: str, output_path: str) -> bool:
    """Download a file from URL to a local path."""
    result = subprocess.run(
        ["curl", "-s", "-o", output_path, "--max-time", "300", url],
        capture_output=True, text=True, timeout=310,
    )
    return result.returncode == 0 and os.path.exists(output_path)


def _create_task(prompt: str, image_url: str = "", model: str = DEFAULT_MODEL, duration: int = DEFAULT_DURATION) -> dict:
    """Create a video generation task. Returns API response with task_id."""
    payload = {
        "model": model,
        "prompt": prompt,
        "duration": duration,
    }
    if image_url:
        payload["image_url"] = image_url

    return _api_post(VIDEO_CREATE, payload)


def _poll_task(task_id: str) -> dict:
    """Poll task status. Returns API response."""
    return _api_get(f"{VIDEO_QUERY}?task_id={task_id}")


def _retrieve_file(file_id: str) -> dict:
    """Retrieve file download info. Returns API response with download_url."""
    return _api_get(f"{FILE_RETRIEVE}?file_id={file_id}")


# ── Tool handler ────────────────────────────────────────────────────────
def minimax_video_generate(
    prompt: str,
    image_url: str = "",
    model: str = DEFAULT_MODEL,
    duration: int = DEFAULT_DURATION,
    **kwargs,
) -> str:
    """Generate video via MiniMax API (async create → poll → download)."""
    if not prompt.strip():
        return json.dumps({
            "success": False,
            "error": "Prompt is required.",
        }, ensure_ascii=False)

    # 1. Create task
    create_resp = _create_task(prompt, image_url, model, duration)

    base = create_resp.get("base_resp", {})
    if base.get("status_code", -1) != 0:
        return json.dumps({
            "success": False,
            "error": f"API error {base.get('status_code')}: {base.get('status_msg')}",
        }, ensure_ascii=False)

    task_id = create_resp.get("data", {}).get("task_id", "")
    if not task_id:
        return json.dumps({
            "success": False,
            "error": "No task_id in API response.",
            "response": create_resp,
        }, ensure_ascii=False)

    # 2. Poll until done
    for attempt in range(MAX_POLL_ATTEMPTS):
        time.sleep(POLL_INTERVAL)
        poll_resp = _poll_task(task_id)

        poll_base = poll_resp.get("base_resp", {})
        if poll_base.get("status_code", -1) != 0:
            return json.dumps({
                "success": False,
                "error": f"Poll error {poll_base.get('status_code')}: {poll_base.get('status_msg')}",
                "task_id": task_id,
            }, ensure_ascii=False)

        status = poll_resp.get("data", {}).get("status", "")
        if status == "Success":
            file_id = poll_resp.get("data", {}).get("file_id", "")
            if not file_id:
                return json.dumps({
                    "success": False,
                    "error": "Task succeeded but no file_id returned.",
                    "task_id": task_id,
                }, ensure_ascii=False)

            # 3. Retrieve file
            file_resp = _retrieve_file(file_id)
            file_base = file_resp.get("base_resp", {})
            if file_base.get("status_code", -1) != 0:
                return json.dumps({
                    "success": False,
                    "error": f"File retrieve error: {file_base.get('status_msg')}",
                    "task_id": task_id,
                    "file_id": file_id,
                }, ensure_ascii=False)

            download_url = file_resp.get("data", {}).get("download_url", "")
            if not download_url:
                return json.dumps({
                    "success": False,
                    "error": "No download_url in file response.",
                    "task_id": task_id,
                    "file_id": file_id,
                }, ensure_ascii=False)

            # 4. Download to cache
            import uuid
            from hermes_constants import get_hermes_home
            cache_dir = get_hermes_home() / "cache" / "video"
            cache_dir.mkdir(parents=True, exist_ok=True)
            ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
            fname = f"minimax_video_{ts}_{uuid.uuid4().hex[:8]}.mp4"
            out_path = cache_dir / fname

            if _download_file(download_url, str(out_path)):
                return json.dumps({
                    "success": True,
                    "file": str(out_path),
                    "task_id": task_id,
                    "file_id": file_id,
                    "model": model,
                    "prompt": prompt,
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "error": "Download failed.",
                    "download_url": download_url,
                    "task_id": task_id,
                }, ensure_ascii=False)

        elif status in ("Failed", "Fail"):
            return json.dumps({
                "success": False,
                "error": f"Task failed with status: {status}",
                "task_id": task_id,
                "detail": poll_resp.get("data", {}),
            }, ensure_ascii=False)

    # Timeout
    return json.dumps({
        "success": False,
        "error": f"Task timed out after {MAX_POLL_ATTEMPTS * POLL_INTERVAL}s.",
        "task_id": task_id,
        "last_status": poll_resp.get("data", {}).get("status", "unknown"),
    }, ensure_ascii=False)


# ── Tool registration ──────────────────────────────────────────────────
def _check_available() -> bool:
    return bool(_load_api_key())


from tools.registry import registry

if _check_available():
    registry.register(
        name="minimax_video_generate",
        toolset="web",
        schema=VIDEO_TOOL_SCHEMA,
        handler=lambda args, **kw: minimax_video_generate(
            prompt=args.get("prompt", ""),
            image_url=args.get("image_url", ""),
            model=args.get("model", DEFAULT_MODEL),
            duration=args.get("duration", DEFAULT_DURATION),
        ),
        emoji="🎬",
    )
