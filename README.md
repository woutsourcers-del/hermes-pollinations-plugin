# Pollinations image backend for Hermes (user plugin)

A drop-in image-generation provider for [Hermes](https://github.com/hermes-agent) so it can
generate images for free again after the fal.ai balance ran out — with one correction to
what was suggested in chat earlier: **Pollinations' free tier does NOT cover image editing.**

## What this plugin does

- **No key set:** text-to-image via the free Classic API (`flux` model). An edit request
  fails immediately with a clear message instead of a cryptic 403.
- **`POLLINATIONS_API_KEY` set:** image edits go to the keyed endpoint with
  `model=kontext` (the source image must be a public URL). **This keyed path is built
  from Pollinations' docs and has NOT been live-verified** — no key was available when
  it was written. Make one test edit after setting the key before relying on it.

## What was verified live (3 Dec 2026, 10:57–11:00 IST)

- **Text-to-image, no key, works:** `GET https://image.pollinations.ai/prompt/…?model=flux`
  returned HTTP 200 and a real JPEG. The provider code in this folder was run
  end-to-end and cached a 768×768 JPEG in `cache/images/`.
- **Free size cap observed:** asked 1024×1024, got 768×768 back. Asking 512 got
  512. So free Classic tops out at 768px on a side, even though the plugin
  requests up to 1024px.
- **Editing is NOT free:** `model=kontext` on the keyless endpoint returns HTTP
  403 — *"kontext isn't part of the Classic API. Use it with a Pollinations API
  key"*. The earlier chat suggestion that Kontext edits for free was wrong.
- **New endpoint needs a key:** `gen.pollinations.ai` returns HTTP 401 without one.
- **Free tier throttles per IP:** after a few rapid calls the Classic API returned
  HTTP 503 — *"at its limit right now. Retry after 10s"*. Wait and retry; don't
  hammer it.

## Install

On the machine whose Hermes does the image work (your VPS gateway — and your
Mac too if you run Hermes there):

```bash
cp -r pollinations ~/.hermes/plugins/image_gen/pollinations/
```

Then restart Hermes (or reload plugins) and select Pollinations as the image-gen
provider:

- `hermes tools` → Image Generation → Pollinations, or
- in `~/.hermes/config.yaml`: `image_gen: {provider: pollinations}`

## Image editing (needs a free API key)

Edits use FLUX.1 Kontext and are **not** covered by the free keyless tier. Get a
free key and add it to `~/.hermes/.env` (secrets only — never in `config.yaml`):

```bash
POLLINATIONS_API_KEY=sk_…
```

- Get the key at https://enter.pollinations.ai/ — GitHub sign-in, no card required.
- Third-party reports — not verified here — say setup quests grant ~$3 of Quest
  Pollen, which covers cheap models including Kontext Pro. Treat that as
  unconfirmed until you see the balance yourself.
- Edits work by URL only: the source image must be a public `http(s)` URL, not a
  local file path. Upload the image somewhere public first, then pass its URL.
- ⚠️ **Not live-verified:** the keyed edit path was built from Pollinations' docs
  and has never been run with a real key. Do one test edit after setting the key;
  it may need one fix after the first live call.

## Test it

- **Text:** ask Hermes to generate an image — should come back in ~5–15s.
- **Edit (needs key):** ask Hermes to edit a public image URL — if it fails, the
  error text says why.

## Files

- `pollinations/__init__.py` — the provider (self-contained: only
  `agent.image_gen_provider` + `requests` + stdlib, so it loads from the user
  plugin dir without touching the Hermes tree).
- `pollinations/plugin.yaml` — manifest; no `requires_env`, since text-to-image
  needs no key.

House rules respected: this is a *user* plugin under `~/.hermes/plugins/` —
nothing in the `hermes-agent` tree was modified.

## License

MIT — see [LICENSE](LICENSE).
