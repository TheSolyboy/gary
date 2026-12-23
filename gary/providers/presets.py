"""The providers `gary setup` offers: what each one is, how it is paid for, and how to reach it.

A preset is only a starting point for a ``[providers.<id>]`` table in ``config.toml``. Nothing
here is read at runtime: once a provider is in the config, the config is the truth. Adding a
provider that speaks the OpenAI chat API is one entry in ``PRESETS``.

Ways to pay (``kind``):

- ``subscription``: a plan the user already pays for, signed in through the browser. ChatGPT
  (OpenAI allows its Codex login in other apps) and Claude (Anthropic does not, see
  ``gary.subscription``; the wizard says so), and Grok (through xAI's own CLI, which is made
  for it, see ``gary.providers.grok_cli``).
- ``key``: an API key, paid per token.
- ``plan``: a monthly coding plan that is used with an API key on its own endpoint.
- ``local``: a model on this machine or the LAN, no key.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SUBSCRIPTION, KEY, PLAN, LOCAL = "subscription", "key", "plan", "local"
KINDS = (SUBSCRIPTION, KEY, PLAN, LOCAL)


@dataclass(frozen=True)
class Preset:
    id: str  # the provider's name in config.toml, and the first half of provider/model
    label: str
    blurb: str  # one line in the wizard's list
    kind: str
    type: str  # the provider type in gary.providers.registry
    base_url: str = ""
    api_key_env: str = ""
    signup: str = ""  # where to get a key, or what the plan is
    models: tuple[str, ...] = ()  # offered when the provider cannot list its own
    prefer: tuple[str, ...] = ()  # model names containing these go to the top of the list
    hide: tuple[str, ...] = ()  # model names containing these are not chat models
    options: dict[str, object] = field(default_factory=dict)  # more keys for the table
    memory: str = "openai"  # the memory engine's LLM provider for this one


# Model ids that are never chat models, whatever the provider lists.
NOT_CHAT = (
    "embed", "whisper", "tts", "dall-e", "image", "moderation", "transcribe", "audio",
    "realtime", "rerank", "search-preview", "computer-use", "guard", "-ocr", "veo", "imagen",
    "sora", "speech", "babbage", "davinci",
)  # fmt: skip

PRESETS: tuple[Preset, ...] = (
    # subscriptions ---------------------------------------------------------------------------
    Preset(
        "chatgpt", "ChatGPT", "Plus, Pro or Team: sign in with your ChatGPT account",
        SUBSCRIPTION, "codex", base_url="https://chatgpt.com/backend-api/codex",
        signup="https://chatgpt.com/pricing", memory="openai-codex",
    ),
    Preset(
        "claude", "Claude", "Pro or Max: sign in with your Claude account",
        SUBSCRIPTION, "anthropic", signup="https://claude.ai/upgrade",
        options={"subscription": True}, memory="claude-code",
        prefer=("opus", "sonnet"),
    ),
    Preset(
        "grok", "Grok", "SuperGrok or X Premium+: sign in with your xAI or X account",
        SUBSCRIPTION, "grok", signup="https://grok.com/plans", memory="",
        prefer=("grok-",),
    ),
    # API keys --------------------------------------------------------------------------------
    Preset(
        "anthropic", "Anthropic", "Claude models, pay per token",
        KEY, "anthropic", api_key_env="ANTHROPIC_API_KEY",
        signup="https://console.anthropic.com/settings/keys", prefer=("opus", "sonnet"),
        memory="anthropic",
    ),
    Preset(
        "openai", "OpenAI", "GPT models, pay per token",
        KEY, "openai", base_url="https://api.openai.com/v1", api_key_env="OPENAI_API_KEY",
        signup="https://platform.openai.com/api-keys", prefer=("gpt-",),
        hide=("gpt-3.5", "gpt-4-", "chatgpt-", "-instruct", "codex-mini"),
    ),
    Preset(
        "openrouter", "OpenRouter", "hundreds of models from every lab behind one key",
        KEY, "openai", base_url="https://openrouter.ai/api/v1", api_key_env="OPENROUTER_API_KEY",
        signup="https://openrouter.ai/keys", prefer=("anthropic/", "openai/", "google/"),
        memory="openrouter",
    ),
    Preset(
        "gemini", "Google Gemini", "Gemini models from Google AI Studio",
        KEY, "openai", base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key_env="GEMINI_API_KEY", signup="https://aistudio.google.com/apikey",
        prefer=("gemini-",), hide=("gemma", "aqa", "learnlm"),
    ),
    Preset(
        "xai", "xAI", "Grok models",
        KEY, "openai", base_url="https://api.x.ai/v1", api_key_env="XAI_API_KEY",
        signup="https://console.x.ai", prefer=("grok-",),
    ),
    Preset(
        "deepseek", "DeepSeek", "strong and cheap open-weight models",
        KEY, "openai", base_url="https://api.deepseek.com/v1", api_key_env="DEEPSEEK_API_KEY",
        signup="https://platform.deepseek.com/api_keys",
        models=("deepseek-chat", "deepseek-reasoner"),
        memory="deepseek",
    ),
    Preset(
        "mistral", "Mistral", "Mistral and Codestral models from Europe",
        KEY, "openai", base_url="https://api.mistral.ai/v1", api_key_env="MISTRAL_API_KEY",
        signup="https://console.mistral.ai/api-keys", prefer=("large", "medium", "codestral"),
    ),
    Preset(
        "groq", "Groq", "open models, very fast",
        KEY, "openai", base_url="https://api.groq.com/openai/v1", api_key_env="GROQ_API_KEY",
        signup="https://console.groq.com/keys", memory="groq",
    ),
    Preset(
        "cerebras", "Cerebras", "open models, very fast",
        KEY, "openai", base_url="https://api.cerebras.ai/v1", api_key_env="CEREBRAS_API_KEY",
        signup="https://cloud.cerebras.ai",
    ),
    Preset(
        "together", "Together AI", "open models: Llama, Qwen, DeepSeek, Kimi and more",
        KEY, "openai", base_url="https://api.together.xyz/v1", api_key_env="TOGETHER_API_KEY",
        signup="https://api.together.ai/settings/api-keys",
    ),
    Preset(
        "fireworks", "Fireworks AI", "open models, fast and cheap",
        KEY, "openai", base_url="https://api.fireworks.ai/inference/v1",
        api_key_env="FIREWORKS_API_KEY", signup="https://fireworks.ai/account/api-keys",
    ),
    Preset(
        "moonshot", "Moonshot (Kimi)", "Kimi models",
        KEY, "openai", base_url="https://api.moonshot.ai/v1", api_key_env="MOONSHOT_API_KEY",
        signup="https://platform.moonshot.ai/console/api-keys", prefer=("kimi-",),
    ),
    Preset(
        "zai", "Z.ai (GLM)", "GLM models",
        KEY, "openai", base_url="https://api.z.ai/api/paas/v4", api_key_env="ZAI_API_KEY",
        signup="https://z.ai/manage-apikey/apikey-list", prefer=("glm-",), memory="zai",
    ),
    Preset(
        "qwen", "Qwen (Alibaba Cloud)", "Qwen models from DashScope",
        KEY, "openai", base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        api_key_env="DASHSCOPE_API_KEY", signup="https://modelstudio.console.alibabacloud.com",
        prefer=("qwen3", "qwen-max", "qwen-plus"),
    ),
    Preset(
        "minimax", "MiniMax", "MiniMax models",
        KEY, "openai", base_url="https://api.minimax.io/v1", api_key_env="MINIMAX_API_KEY",
        signup="https://platform.minimax.io", memory="minimax",
    ),
    Preset(
        "nvidia", "NVIDIA", "open models on NVIDIA's cloud, free to try",
        KEY, "openai", base_url="https://integrate.api.nvidia.com/v1",
        api_key_env="NVIDIA_API_KEY", signup="https://build.nvidia.com",
    ),
    Preset(
        "huggingface", "Hugging Face", "open models through Inference Providers",
        KEY, "openai", base_url="https://router.huggingface.co/v1", api_key_env="HF_TOKEN",
        signup="https://huggingface.co/settings/tokens",
    ),
    Preset(
        "vercel", "Vercel AI Gateway", "models from many labs behind one key",
        KEY, "openai", base_url="https://ai-gateway.vercel.sh/v1",
        api_key_env="AI_GATEWAY_API_KEY", signup="https://vercel.com/ai-gateway",
        prefer=("anthropic/", "openai/", "google/"),
    ),
    # coding plans ----------------------------------------------------------------------------
    Preset(
        "zai-coding", "GLM Coding Plan", "Z.ai's monthly plan, used with its own key",
        PLAN, "openai", base_url="https://api.z.ai/api/coding/paas/v4",
        api_key_env="ZAI_CODING_API_KEY", signup="https://z.ai/subscribe",
        prefer=("glm-",), memory="zai",
    ),
    Preset(
        "kimi-coding", "Kimi Code", "Moonshot's monthly coding plan",
        PLAN, "openai", base_url="https://api.kimi.com/coding/v1",
        api_key_env="KIMI_CODING_API_KEY", signup="https://www.kimi.com/coding",
        prefer=("kimi",),
    ),
    Preset(
        "minimax-coding", "MiniMax Coding Plan", "MiniMax's monthly plan, used with its own key",
        PLAN, "openai", base_url="https://api.minimax.io/v1",
        api_key_env="MINIMAX_CODING_API_KEY", signup="https://platform.minimax.io/subscribe/coding-plan",
        memory="minimax",
    ),
    # local -----------------------------------------------------------------------------------
    Preset(
        "ollama", "Ollama", "models on this machine with Ollama",
        LOCAL, "openai", base_url="http://localhost:11434/v1", memory="ollama",
    ),
    Preset(
        "lmstudio", "LM Studio", "models on this machine with LM Studio",
        LOCAL, "openai", base_url="http://localhost:1234/v1", memory="lmstudio",
    ),
    Preset(
        "local", "Another OpenAI-compatible server",
        "llama.cpp, vLLM, a server on your LAN: give its URL",
        LOCAL, "openai", base_url="",
    ),
)  # fmt: skip

BY_ID = {preset.id: preset for preset in PRESETS}


def by_kind(kind: str) -> list[Preset]:
    return [preset for preset in PRESETS if preset.kind == kind]


def chat_models(preset: Preset, listed: list[str]) -> list[str]:
    """The models worth offering from what a provider listed: no embeddings, images or audio,
    the preferred ones first, then the rest by name, newest-looking first."""
    hidden = NOT_CHAT + preset.hide
    usable = [m for m in dict.fromkeys(listed) if not any(h in m.lower() for h in hidden)]
    usable.sort(reverse=True)  # gpt-5.5 before gpt-5, claude-opus-5-5 before claude-opus-4
    if preset.prefer:
        first = [m for m in usable if any(p in m.lower() for p in preset.prefer)]
        usable = first + [m for m in usable if m not in first]
    return usable
