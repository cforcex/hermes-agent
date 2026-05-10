"""DeepSeek provider profile."""

from providers import register_provider
from providers.base import ProviderProfile


class DeepSeekProfile(ProviderProfile):
    """DeepSeek provider with thinking/reasoning support."""
    
    def build_api_kwargs_extras(
        self,
        *,
        reasoning_config: dict | None = None,
        supports_reasoning: bool = False,
        **context,
    ) -> tuple[dict, dict]:
        """Add thinking extra_body for DeepSeek reasoning.
        
        DeepSeek requires both reasoning_effort (top-level) and
        extra_body.thinking.type="enabled" to activate extended thinking.
        """
        extra = {}
        top = {}
        if reasoning_config and supports_reasoning:
            # Pass reasoning effort as top-level kwarg (handled by caller)
            # Add thinking extra_body for DeepSeek native thinking mode
            extra["thinking"] = {"type": "enabled"}
        return extra, top


deepseek = DeepSeekProfile(
    name="deepseek",
    aliases=("deepseek-chat",),
    env_vars=("DEEPSEEK_API_KEY",),
    display_name="DeepSeek",
    description="DeepSeek — native DeepSeek API",
    signup_url="https://platform.deepseek.com/",
    fallback_models=(
        "deepseek-chat",
        "deepseek-reasoner",
    ),
    base_url="https://api.deepseek.com/v1",
)

register_provider(deepseek)
