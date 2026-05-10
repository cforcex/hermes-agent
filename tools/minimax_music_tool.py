#!/usr/bin/env python3
"""MiniMax Music Generation tool for Hermes Agent.

Calls MiniMax API directly for AI music generation.
Supports lyrics + prompt, or instrumental mode.

Endpoint:
  POST /v1/music_generation — generate music

Model: music-2.6

Auth: MINIMAX_API_KEY from ~/.hermes/.env
"""

import json
import os
import subprocess

# ── API config ────────────────────────────────────────────────────────
API_HOST = "https://api.minimaxi.com"
MUSIC_ENDPOINT = "/v1/music_generation"

DEFAULT_MODEL = "music-2.6"

# ── Tool schema ────────────────────────────────────────────────────────
MUSIC_TOOL_SCHEMA = {
    "name": "minimax_music_generate",
    "description": (
        "Generate AI music / song from a text prompt and optional lyrics using MiniMax music-2.6 model. "
        "The result is an audio file (mp3) downloaded to the local cache. "
        "For instrumental music, omit the lyrics parameter and describe the mood, genre, and style in the prompt. "
        "For vocals, provide lyrics and describe vocal style, language, and mood in the prompt. "
        "Music is generated in one synchronous API call (typically 10-30s). "
        "Costs tokens from your Token Plan quota."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Description of the music to generate. Describe genre, mood, tempo, instruments, vocal style, language, etc. E.g., 'A cheerful pop song with piano and light drums, female vocals in Chinese, upbeat and energetic'",
            },
            "lyrics": {
                "type": "string",
                "description": "Optional lyrics text for vocal music. Omit for instrumental-only generation.",
            },
            "instrumental": {
                "type": "boolean",
                "description": "Set to true for instrumental music (no vocals). Default: false.",
                "default": False,
            },
            "model": {
                "type": "string",
                "enum": ["music-2.6"],
                "description": "Model to use. Currently only music-2.6 is available.",
                "default": "music-2.6",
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


def _api_post(endpoint: str, payload: dict, timeout: int = 120) -> dict:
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


def _download_file(url: str, output_path: str) -> bool:
    """Download a file from URL to a local path."""
    result = subprocess.run(
        ["curl", "-s", "-o", output_path, "--max-time", "120", url],
        capture_output=True, text=True, timeout=130,
    )
    return result.returncode == 0 and os.path.exists(output_path)


# ── Tool handler ────────────────────────────────────────────────────────
def minimax_music_generate(
    prompt: str,
    lyrics: str = "",
    instrumental: bool = False,
    model: str = DEFAULT_MODEL,
    **kwargs,
) -> str:
    """Generate music via MiniMax API."""
    if not prompt.strip():
        return json.dumps({
            "success": False,
            "error": "Prompt is required.",
        }, ensure_ascii=False)

    payload = {
        "model": model,
        "prompt": prompt,
    }

    if lyrics.strip():
        payload["lyrics"] = lyrics
    if instrumental:
        payload["is_instrumental"] = True

    resp = _api_post(MUSIC_ENDPOINT, payload)

    base = resp.get("base_resp", {})
    if base.get("status_code", -1) != 0:
        return json.dumps({
            "success": False,
            "error": f"API error {base.get('status_code')}: {base.get('status_msg')}",
        }, ensure_ascii=False)

    # Music response contains either audio URL or hex-encoded audio data
    import uuid
    from hermes_constants import get_hermes_home
    cache_dir = get_hermes_home() / "cache" / "audio"
    cache_dir.mkdir(parents=True, exist_ok=True)
    ts = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")

    data = resp.get("data", {})
    audio_url = data.get("audio_url", "") or data.get("url", "")
    hex_audio = data.get("audio", "")

    if hex_audio:
        # MiniMax returns hex-encoded audio data directly (most common path)
        fname = f"minimax_music_{ts}_{uuid.uuid4().hex[:8]}.mp3"
        out_path = cache_dir / fname
        try:
            audio_bytes = bytes.fromhex(hex_audio)
            out_path.write_bytes(audio_bytes)
            return json.dumps({
                "success": True,
                "file": str(out_path),
                "model": model,
                "prompt": prompt,
            }, ensure_ascii=False)
        except ValueError as e:
            return json.dumps({
                "success": False,
                "error": f"Failed to decode hex audio: {e}",
            }, ensure_ascii=False)
    elif audio_url:
        # Some API versions return a download URL instead
        fname = f"minimax_music_{ts}_{uuid.uuid4().hex[:8]}.mp3"
        out_path = cache_dir / fname

        if _download_file(audio_url, str(out_path)):
            return json.dumps({
                "success": True,
                "file": str(out_path),
                "model": model,
                "prompt": prompt,
            }, ensure_ascii=False)
        else:
            return json.dumps({
                "success": False,
                "error": "Download failed.",
                "audio_url": audio_url,
            }, ensure_ascii=False)
    else:
        return json.dumps({
            "success": False,
            "error": "No audio data in API response.",
            "response_keys": list(data.keys()) if data else [],
        }, ensure_ascii=False)


# ── Tool registration ──────────────────────────────────────────────────
def _check_available() -> bool:
    return bool(_load_api_key())


from tools.registry import registry

if _check_available():
    registry.register(
        name="minimax_music_generate",
        toolset="web",
        schema=MUSIC_TOOL_SCHEMA,
        handler=lambda args, **kw: minimax_music_generate(
            prompt=args.get("prompt", ""),
            lyrics=args.get("lyrics", ""),
            instrumental=args.get("instrumental", False),
            model=args.get("model", DEFAULT_MODEL),
        ),
        emoji="🎵",
    )
