"""Pollinations image generation backend for Hermes (user plugin).

Install as a *user* plugin — never in the hermes-agent tree (house rule: no new
third-party-product plugins in-tree; user backends ship standalone):

    ~/.hermes/plugins/image_gen/pollinations/
        __init__.py
        plugin.yaml

Then pick it in ``hermes tools`` → Image Generation → Pollinations, or set
``image_gen: {provider: pollinations}`` in ``~/.hermes/config.yaml``.

What is verified live (2026-12-03, from this run — not from docs alone):
  * Text-to-image, no key: ``GET https://image.pollinations.ai/prompt/<prompt>
    ?model=flux&width=512&height=512`` returned HTTP 200 and a real 512x512 JPEG.
  * Editing is NOT free: ``model=kontext`` on that same keyless endpoint returns
    HTTP 403 ``"kontext isn't part of the Classic API. Use it with a
    Pollinations API key"``. Editing therefore needs ``POLLINATIONS_API_KEY``.
  * The new unified endpoint ``gen.pollinations.ai`` returns HTTP 401 without a
    key — it is not a free anonymous route.
  * The free Classic API is throttled per IP: after a few rapid calls it returned
    HTTP 503 ``"The Classic API is at its limit right now. Retry after 10s"``.

What is NOT verified here (no key was available in this run): the keyed edit
path below (``gen.pollinations.ai`` + ``model=kontext`` + Bearer key) is built
from Pollinations' published docs. Make one test edit after setting the key
before relying on it. Third-party reports (not verified here) say a free key
from https://enter.pollinations.ai earns ~$3 of Quest Pollen from setup quests,
which covers cheap models including Kontext Pro — treat that as unconfirmed.
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO,
    ImageGenProvider,
    error_response,
    resolve_aspect_ratio,
    save_b64_image,
    success_response,
)

logger = logging.getLogger(__name__)

# Keyless Classic API (free, one model, rate-limited per IP).
_CLASSIC_BASE = "https://image.pollinations.ai/prompt"
# Keyed unified API (docs-based; see module docstring — not live-verified here).
_KEYED_BASE = "https://gen.pollinations.ai/image"

_MODELS: Dict[str, Dict[str, Any]] = {
    "flux": {
        "display": "FLUX.1 schnell (free, keyless)",
        "speed": "~5-15s",
        "strengths": "Text-to-image, no key or signup. The only model on the free Classic API.",
        "price": "Free (Classic API, rate-limited per IP)",
    },
    "kontext": {
        "display": "FLUX.1 Kontext (edit — key required)",
        "speed": "~20-60s",
        "strengths": "Image-to-image editing from a source URL. NOT on the free Classic API.",
        "price": "Pollinations API key required (Quest Pollen / paid)",
    },
}
DEFAULT_MODEL = "flux"

# Hermes' 3 abstract ratios -> pixels. Kept at <=1024 on the free tier.
_SIZES = {"landscape": (1024, 768), "square": (1024, 1024), "portrait": (768, 1024)}
_CONTENT_TYPE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp"}

_TIMEOUT_SECONDS = 180


def _get_key() -> Optional[str]:
    """Pollinations key from the secret scope (never bare os.environ — one process
    serves many profiles, and the launch profile's env must not leak)."""
    try:
        from agent.secret_scope import get_secret

        key = get_secret("POLLINATIONS_API_KEY")
        return key.strip() if isinstance(key, str) and key.strip() else None
    except Exception:  # noqa: BLE001 — unscoped / missing secret just means keyless mode
        return None


class PollinationsImageGenProvider(ImageGenProvider):
    """Pollinations backend: free keyless text-to-image (flux), keyed editing (kontext)."""

    provider_id = "pollinations"
    label = "Pollinations"

    @property
    def name(self) -> str:
        return self.provider_id

    @property
    def display_name(self) -> str:
        return self.label

    def is_available(self) -> bool:
        # No key needed for the text path; must never raise or touch the network.
        return True

    def list_models(self) -> List[Dict[str, Any]]:
        return [{"id": mid, **meta} for mid, meta in _MODELS.items()]

    def default_model(self) -> Optional[str]:
        return DEFAULT_MODEL

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": "Pollinations",
            "badge": "free",
            "tag": "Free keyless text-to-image (FLUX). Image editing needs a free API key from enter.pollinations.ai.",
            "env_vars": [{
                "key": "POLLINATIONS_API_KEY",
                "prompt": "Pollinations API key (optional — only needed for image editing with kontext)",
                "url": "https://enter.pollinations.ai/",
            }],
        }

    def capabilities(self) -> Dict[str, Any]:
        # Edit is advertised; generate() fails clearly when no key is set, naming the fix.
        return {"modalities": ["text", "image"], "max_reference_images": 1, "supports_upscale": False}

    def generate(
        self, prompt: str, aspect_ratio: str = DEFAULT_ASPECT_RATIO, *,
        image_url: Optional[str] = None, reference_image_urls: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        prompt = (prompt or "").strip()
        aspect = resolve_aspect_ratio(aspect_ratio)
        if not prompt:
            return error_response(
                error="Prompt is required and must be a non-empty string",
                error_type="invalid_argument", provider="pollinations",
                prompt=prompt, aspect_ratio=aspect)
        sources = [s.strip() for s in [image_url, *(reference_image_urls or [])]
                   if isinstance(s, str) and s.strip()]
        editing = bool(sources)
        model = kwargs.get("model") if isinstance(kwargs.get("model"), str) else None
        model = model if model in _MODELS else ("kontext" if editing else DEFAULT_MODEL)
        key = _get_key()

        if editing and key is None:
            return error_response(
                error=("Pollinations' free Classic API does not include image editing: "
                       "kontext returns 403 without a key. Set POLLINATIONS_API_KEY in "
                       "~/.hermes/.env (free key at https://enter.pollinations.ai/ — "
                       "setup quests reportedly grant ~$3 of Quest Pollen) and retry, "
                       "or use a text-only prompt."),
                error_type="auth_required", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        if editing:
            source = sources[0]
            if not source.lower().startswith(("http://", "https://")):
                return error_response(
                    error=("Pollinations edits by URL only — the source must be a public "
                           "http(s) URL, not a local file path. Upload the image somewhere "
                           "public first, then pass its URL as image_url."),
                    error_type="invalid_argument", provider="pollinations", model=model,
                    prompt=prompt, aspect_ratio=aspect)
            if len(sources) > 1:
                logger.warning("Pollinations kontext takes one source image; ignoring %d extra refs",
                               len(sources) - 1)

        width, height = _SIZES[aspect]
        seed = kwargs.get("seed") if isinstance(kwargs.get("seed"), int) else None
        if editing:
            # Keyed path — docs-based, not live-verified in this run (see module docstring).
            url = f"{_KEYED_BASE}/{quote(prompt, safe='')}"
            params: Dict[str, Any] = {"model": "kontext", "image": sources[0],
                                       "width": width, "height": height}
            headers = {"Authorization": f"Bearer {key}"}
        else:
            url = f"{_CLASSIC_BASE}/{quote(prompt, safe='')}"
            params = {"model": model, "width": width, "height": height, "nologo": "true"}
            headers = {}
        if seed is not None:
            params["seed"] = seed
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=_TIMEOUT_SECONDS)
        except requests.Timeout:
            return error_response(
                error=f"Pollinations request timed out after {_TIMEOUT_SECONDS}s — retry shortly.",
                error_type="timeout", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        except requests.RequestException as exc:
            return error_response(
                error=f"Pollinations connection error: {exc}",
                error_type="connection_error", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if resp.status_code in (429, 503) or "application/json" in content_type:
            try:
                detail = (resp.json().get("error") or {}).get("message") or resp.text[:300]
            except Exception:  # noqa: BLE001
                detail = resp.text[:300]
            retry_hint = (" The free Classic API is rate-limited per IP — wait ~10-60s and retry."
                          if resp.status_code in (429, 503) else "")
            return error_response(
                error=f"Pollinations returned HTTP {resp.status_code}: {detail}.{retry_hint}",
                error_type="api_error", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        if resp.status_code != 200 or not content_type.startswith("image/"):
            return error_response(
                error=f"Pollinations returned HTTP {resp.status_code} with unexpected content ({content_type or 'unknown'}).",
                error_type="invalid_response", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        if not resp.content:
            return error_response(
                error="Pollinations returned an empty image.",
                error_type="empty_response", provider="pollinations", model=model,
                prompt=prompt, aspect_ratio=aspect)
        ext = _CONTENT_TYPE_EXT.get(content_type, "png")
        try:
            image_ref = str(save_b64_image(
                base64.b64encode(resp.content).decode("ascii"),
                prefix=f"pollinations_{model}", extension=ext))
        except Exception as exc:  # noqa: BLE001 — cache failure must not lose the image
            logger.warning("Pollinations image could not be cached (%s); returning data URL.", exc)
            image_ref = f"data:{content_type};base64,{base64.b64encode(resp.content).decode('ascii')}"
        return success_response(
            image=image_ref, model=model, prompt=prompt, aspect_ratio=aspect,
            provider="pollinations", modality="image" if editing else "text",
            extra={"pollinations_keyless": key is None})


def register(ctx) -> None:
    """Plugin entry point — wire ``PollinationsImageGenProvider`` into the registry."""
    ctx.register_image_gen_provider(PollinationsImageGenProvider())
