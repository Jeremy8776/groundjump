# Choose a model

[Back to the README](../README.md)

```powershell
uv run groundjump model
```

This lists what you can connect to on this computer and remembers the one you pick. You can also name one directly, for
example `uv run groundjump model claude:haiku`, or use `--model` for a single run. Without a choice, Groundjump uses the
largest suitable Ollama model that runs on your computer and fits your graphics card. It never chooses an online service by itself, even when a
key is set.

| Provider | Example | Key |
|---|---|---|
| Ollama, local | `ollama:gemma4:26b` | none |
| LM Studio, local | `lmstudio:my-model` | none |
| vLLM, local | `vllm:my-model` | none |
| Any OpenAI-compatible server | `custom:my-model` with `--base-url` | optional |
| Claude, with your own subscription | `claude:haiku`, `claude:sonnet`, `claude:opus` | none. Off by default, see below |
| OpenAI | `openai:gpt-6-luna` | needed |
| Anthropic, with an API key | `anthropic:claude-haiku-5-5` | needed |
| Gemini | `gemini:gemini-3.5-flash-lite` | needed |

Advice:

- **Local:** `gemma4:26b` (18 GB) works well on a 24 GB card. The smaller `gemma4` (9.6 GB) is fine for short
  tasks but loses track of longer ones. With it, expect to be asked to send the same thing twice.
- **Hosted:** pick a small, fast model. Speed to the first word matters more here than depth.
- **Anthropic:** `anthropic:` without a model name means Claude Haiku 5.5. A model that you name is kept.
- **Your own server:** the address in `--base-url` usually ends in `/v1`. Groundjump says at the start when a server on your computer or
  your network does not answer like a model server.
- **No model at all:** simple orders still work, such as "open YouTube", "press Save", "scroll down" and "undo".

Two options help: `--effort` sets how hard the model thinks, and `--pace careful` shows each step and looks
at the screen again after it. A hosted model gets extra room for thinking: 6,000 tokens at `minimal` and `low`, 25,000 above that. You only
pay for what it uses.

When a hosted model is busy, Groundjump asks up to two more times, as long as nothing of the answer has arrived. It does not do that when
your credit is used up. "Stop" ends the wait at once.

## Your Claude subscription

**Off by default, and for your own use on your own computer only.** Anthropic does not allow products for other people to
offer Claude subscription sign-in without its approval. Do not switch this on for others or build a service on it. Use an
API key for that. To allow it for yourself, put this line at the top of `~/.groundjump/config.toml`:

```toml
claude_subscription = true
```

Then install [Claude Code](https://claude.com/claude-code), sign in with your Claude account and pick the model:

```powershell
claude auth login
```

```powershell
uv run groundjump model claude:haiku
```

- Groundjump starts the official `claude` program and never sees your sign-in. It ignores any API key while doing this.
- Use counts towards the same limits as the rest of your Claude plan.
- One connection is kept open, and the conversation in it is emptied after each reply. In a few runs with `claude:haiku`,
  an order needing one reply usually took 1.3 to 1.6 seconds. Now and then the service took about 5 seconds to begin.
- **"Waiting for Claude haiku"** is mostly Haiku thinking, at every step of a longer order. No setting was found that turns this off, so
  Groundjump asks it to keep that short. `claude:opus` thinks less. Measured on 17/12/2026 with two steps of making slides, 16 replies
  each, before that request was added: the first action came after 2.5 seconds with Haiku and 1.1 with Opus. With it, 2.1 with Haiku.
  Opus uses up more of your plan's limits.
- Claude can only write text here. It gets no tools and none of your Claude Code settings, memory or servers.
- If Claude Code is signed in with an API key instead, Groundjump refuses, because that is billed separately. `claude auth
  login` changes the sign-in for Claude Code everywhere on your computer, and `claude auth login --console` changes it back.

## API keys

Set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GROUNDJUMP_API_KEY` (for `custom`). Or store
the key in the credential store of your operating system. It asks for the key and does not show it:

```powershell
uv run groundjump key anthropic
```

Groundjump never prints keys, logs them or writes them to a file. The keys of OpenAI, Anthropic and Gemini are only sent to those
companies. For any other server, such as OpenRouter, use `custom` with its own key:

```powershell
uv run groundjump --model custom:my-model --base-url https://openrouter.ai/api/v1
```

With a key, the address has to start with https, unless the server runs on your own computer.

## Where a model runs

At the start, Groundjump says whether the model is on this computer. A server elsewhere on your network, and a model in
[Ollama's cloud](https://docs.ollama.com/cloud) (its name ends in `cloud`), are not. Those get the same protection as any online model: what
looks like a key, a card number or a one-time code is hidden from them. A tunnel or proxy on your own computer cannot be told apart
from a local model.

If Ollama starts after Groundjump, that is fine: Groundjump asks it about the model at your next order. Until it knows where the model runs,
it hides private text as for an online model.
