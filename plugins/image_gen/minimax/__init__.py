"""MiniMax image generation backend.

Exposes MiniMax's ``image-01`` model as an :class:`ImageGenProvider`
implementation. Uses the synchronous MiniMax Image Generation API
(``POST /v1/image_generation``) which returns image URLs directly.

Model: image-01
Speed: ~20s
Strengths: Chinese prompt understanding, no VPN needed in China
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO,
    ImageGenProvider,
    error_response,
    resolve_aspect_ratio,
    success_response,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model catalog
# ---------------------------------------------------------------------------

API_MODEL = "image-01"
API_URL = "https://api.minimaxi.com/v1/image_generation"

# aspect_ratio mapping: Hermes name → MiniMax aspect_ratio
_SIZE_MAP = {
    "landscape": "16:9",
    "square": "1:1",
    "portrait": "9:16",
}

_MODELS: Dict[str, Dict[str, Any]] = {
    "image-01": {
        "display": "MiniMax image-01",
        "speed": "~20s",
        "strengths": "Chinese prompt, no VPN, good quality",
        "price": "~$0.02/img",
    },
}

DEFAULT_MODEL = "image-01"


def _resolve_model() -> Tuple[str, Dict[str, Any]]:
    """Always returns image-01 (single model)."""
    return DEFAULT_MODEL, _MODELS[DEFAULT_MODEL]


def _download_image(url: str, output_dir: Path, prefix: str = "minimax") -> Path:
    """Download image from URL to cache directory."""
    import uuid
    import datetime

    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    short = uuid.uuid4().hex[:8]
    path = output_dir / f"{prefix}_{ts}_{short}.png"

    result = subprocess.run(
        ["curl", "-s", "-o", str(path), "--max-time", "120", url],
        capture_output=True, text=True, timeout=130,
    )
    if result.returncode != 0 or not path.exists():
        raise RuntimeError(f"Failed to download image: {result.stderr}")
    return path


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class MiniMaxImageGenProvider(ImageGenProvider):
    """MiniMax ``image-01`` backend."""

    @property
    def name(self) -> str:
        return "minimax"

    @property
    def display_name(self) -> str:
        return "MiniMax"

    def is_available(self) -> bool:
        return bool(os.environ.get("MINIMAX_API_KEY"))

    def list_models(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": model_id,
                "display": meta["display"],
                "speed": meta["speed"],
                "strengths": meta["strengths"],
                "price": meta.get("price", ""),
            }
            for model_id, meta in _MODELS.items()
        ]

    def default_model(self) -> Optional[str]:
        return DEFAULT_MODEL

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": "MiniMax",
            "badge": "paid",
            "tag": "image-01 — Chinese prompt, no VPN needed",
            "env_vars": [
                {
                    "key": "MINIMAX_API_KEY",
                    "prompt": "MiniMax API key",
                    "url": "https://platform.minimaxi.com",
                },
            ],
        }

    def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        prompt = (prompt or "").strip()
        aspect = resolve_aspect_ratio(aspect_ratio)

        if not prompt:
            return error_response(
                error="Prompt is required and must be a non-empty string",
                error_type="invalid_argument",
                provider="minimax",
                aspect_ratio=aspect,
            )

        api_key = os.environ.get("MINIMAX_API_KEY")
        if not api_key:
            return error_response(
                error=(
                    "MINIMAX_API_KEY not set. Add it to ~/.hermes/.env "
                    "or run `hermes setup`."
                ),
                error_type="auth_required",
                provider="minimax",
                aspect_ratio=aspect,
            )

        tier_id, meta = _resolve_model()
        mm_ratio = _SIZE_MAP.get(aspect, "1:1")

        payload = {
            "model": API_MODEL,
            "prompt": prompt,
            "aspect_ratio": mm_ratio,
            "response_format": "url",
            "n": 1,
            "prompt_optimizer": True,
        }

        try:
            result = subprocess.run(
                [
                    "curl", "-s",
                    "-X", "POST", API_URL,
                    "-H", f"Authorization: Bearer {api_key}",
                    "-H", "Content-Type: application/json",
                    "--max-time", "120",
                    "-d", json.dumps(payload),
                ],
                capture_output=True, text=True, timeout=130,
            )

            resp = json.loads(result.stdout)

            base = resp.get("base_resp", {})
            status_code = base.get("status_code", -1)
            if status_code != 0:
                status_msg = base.get("status_msg", "Unknown error")
                return error_response(
                    error=f"MiniMax API error (code {status_code}): {status_msg}",
                    error_type="api_error",
                    provider="minimax",
                    model=tier_id,
                    prompt=prompt,
                    aspect_ratio=aspect,
                )

            urls = resp.get("data", {}).get("image_urls", [])
            if not urls:
                return error_response(
                    error="MiniMax returned no image URLs",
                    error_type="empty_response",
                    provider="minimax",
                    model=tier_id,
                    prompt=prompt,
                    aspect_ratio=aspect,
                )

            # Download to cache
            from hermes_constants import get_hermes_home
            cache_dir = get_hermes_home() / "cache" / "images"
            saved_path = _download_image(urls[0], cache_dir, prefix="minimax")
            image_ref = str(saved_path)

        except subprocess.TimeoutExpired:
            return error_response(
                error="MiniMax image generation timed out after 130s",
                error_type="timeout",
                provider="minimax",
                model=tier_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )
        except Exception as exc:
            logger.debug("MiniMax image generation failed", exc_info=True)
            return error_response(
                error=f"MiniMax image generation failed: {exc}",
                error_type="api_error",
                provider="minimax",
                model=tier_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        return success_response(
            image=image_ref,
            model=tier_id,
            prompt=prompt,
            aspect_ratio=aspect,
            provider="minimax",
            extra={"aspect_ratio_minimax": mm_ratio},
        )


# ---------------------------------------------------------------------------
# Plugin entry point
# ---------------------------------------------------------------------------


def register(ctx) -> None:
    """Plugin entry point — wire MiniMaxImageGenProvider into the registry."""
    ctx.register_image_gen_provider(MiniMaxImageGenProvider())
