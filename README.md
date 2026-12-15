# Slipstream

Talk to your computer and it works the app in front of you, live. You can use almost any model,
including one that runs on your own machine.

Slipstream reads the screen through the accessibility tree, the same list of buttons and fields that
screen readers use. It only asks for a picture when that list is not enough. This makes it fast, and it
makes the safety check more reliable, because the check sees the real name of a button.

**Status: early version, Windows first.** It has been tested on one Windows 11 computer. The macOS and
Linux parts are written but have never been run. See [What is tested](#what-is-tested).

## Start

You need [uv](https://docs.astral.sh/uv/). It fetches Python and all libraries by itself. On Windows:

```powershell
winget install astral-sh.uv
```

Then, from this folder:

```powershell
uv run slipstream
```

It works on your real desktop, in the window behind the terminal. Say or type an order, for example:

- `open Gmail`, `open bbc.co.uk`, `open Notepad`
- `put this on the left half`, `move Chrome to the other screen`, `minimise this`, `make it full width`
- `scroll down`, `press Save`, `set subject to lunch`
- `write Andrew an email about lunch on Friday and send it`

Only the last one needs a model. The others are carried out at once. Slipstream asks before it presses Send. Answer
`yes` or `no`. You can correct it while it works: "no, the other one". Type `quit` to leave.

To try it without touching your own windows, use `uv run slipstream demo`. It opens a small test window, and Slipstream
can see and touch only that.

### On screen

- **A bubble** lives beside your cursor: a small droplet with eyes. It trails your mouse, shows by movement and colour
  what Slipstream is doing, and dozes off when there is nothing to do. It fades while you drag, or when an app hides the
  cursor, unless it has something to tell you. With "Animation effects" off in Windows, it no longer hops, wobbles or blinks.
- **Its words** appear next to it: what it is doing, its questions and its answers. When there is something to read, it
  stands still. It steps aside when your cursor wants that place, and follows once your cursor rests far away.
- **A green pointer** leaves the bubble, glides to each button or field Slipstream works on, and a ring shows each click. It is only a
  drawing: clicks go through it, and the work never waits for it. Afterwards it goes back into the bubble.
- **Your own mouse stays yours.** You can go on using it while Slipstream works. Most steps do not touch it. Some apps only
  react to a real click or wheel turn. Then Slipstream borrows your mouse for about a twentieth of a second, longer for
  scrolling and dragging, and puts it back. Typing key by key still needs its window in front.
- **Answers** are shown larger. Say or type `bigger`, `make that smaller` or `hide that`. This needs no model, and the
  size you choose stays until you quit. An answer goes away by itself, later for longer text. Without one on screen, these words are ordinary orders, so `hide this` then minimises the window.
- **Notes** point to their element with an arrow, for example after `show me where to change my password`. `hide the
  notes` clears them.
- **Optional: stop by moving the mouse.** With `mouse_stops = true` in the settings, moving your mouse stops the running
  task. Small knocks do not count, and neither does moving it while Slipstream waits for your yes or your answer.

The bubble and the pointer exist only on Windows. On macOS and Linux, a status line at the bottom of the screen and an
answer card beside the window take their place.

All of this shows up in your screenshots and screen recordings. Only the pictures Slipstream takes for its own model
leave it out, on Windows. For each of those pictures, the drawings are missing from a recording for about 25 ms, which is
one or two frames. You do not see that on the screen itself. Most orders need no picture.

### Voice

Speech is recognised on your own computer. Download the speech model once (about 145 MB, from
huggingface.co/Systran):

```powershell
uv run slipstream voice-setup
```

Slipstream then listens all the time. Start with its name: **"Slipstream, press New Game"**. For 10 seconds after
each order, and after it asks you something or finishes a spoken task, you can leave the name out. What you say can
also change a task that is already running. "Stop" always works, with or without the name.

Press **F9** to turn the microphone off and on. The bubble tells you which it is.

**Choose a microphone:**

```powershell
uv run slipstream mic
```

This lists your microphones and remembers the one you pick. You can also change it while Slipstream runs: type `mic`
to see the list, then for example `mic 2`, or `mic default` to follow the system. `--mic` sets one for a single run.

**If it does not react,** run this and talk for 20 seconds. It shows how loud you are, what it heard, and whether it
caught the name. No order is carried out:

```powershell
uv run slipstream mic test
```

If it keeps mishearing the name, choose another one with `name = "..."` under `[voice]` in the settings.

**Push to talk** is off unless you ask for it. Start with `--listen push`, or set `listen = "push"` in the
settings, then hold F9 while you talk. `--listen off` turns voice off.

### Keys

| Key | What it does |
|---|---|
| F9 | Microphone off or on. With push to talk: hold to talk |
| Ctrl+Alt+Backspace | Stop at once |
| Esc | Also stops, but only while a task is running |
| Ctrl+Alt+Enter | Open a box to type an order |
| Ctrl+Alt+Y / Ctrl+Alt+N | Yes / no |

If the stop key is already used by another program, Slipstream does not start.

### Other commands

| Command | What it does |
|---|---|
| `uv run slipstream doctor` | Shows which models, keys, microphone and speech model it found |
| `uv run slipstream bench` | Measures speed in the test window |
| `uv run slipstream inspect` | Shows how well it can read the window behind the terminal. Add `--text` to list the elements |
| `uv run slipstream --order "scroll down"` | Carries out one order, then leaves |

## Choose a model

```powershell
uv run slipstream model
```

This lists what you can connect to on this computer and remembers the one you pick. You can also name one directly, for
example `uv run slipstream model claude:haiku`, or use `--model` for a single run. Without a choice, Slipstream uses the
largest suitable Ollama model that fits your graphics card. It never chooses an online service by itself, even when a
key is set.

| Provider | Example | Key |
|---|---|---|
| Ollama, local | `ollama:gemma4:26b` | none |
| LM Studio, local | `lmstudio:my-model` | none |
| vLLM, local | `vllm:my-model` | none |
| Any OpenAI-compatible server | `custom:my-model` with `--base-url` | optional |
| Claude, with your subscription | `claude:haiku`, `claude:sonnet`, `claude:opus` | none, see below |
| OpenAI | `openai:gpt-6-luna` | needed |
| Anthropic, with an API key | `anthropic:claude-haiku-5-5` | needed |
| Gemini | `gemini:gemini-3.5-flash-lite` | needed |

Advice:

- **Local:** `gemma4:26b` (18 GB) works well on a 24 GB card. The smaller `gemma4` (9.6 GB) is fine for short
  tasks but loses track of longer ones. With it, expect to be asked to send the same thing twice.
- **Hosted:** pick a small, fast model. Speed to the first word matters more here than depth.
- **No model at all:** simple orders still work, such as "open YouTube", "press Save", "scroll down" and "undo".

Two options help: `--effort` sets how hard the model thinks, and `--pace careful` shows each step and looks
at the screen again after it.

### Your Claude subscription

Install [Claude Code](https://claude.com/claude-code), then sign in with your Claude account and pick the model:

```powershell
claude auth login
```

```powershell
uv run slipstream model claude:haiku
```

- Slipstream starts the official `claude` program and never sees your sign-in. It ignores any API key while doing this.
- Use counts towards the same limits as the rest of your Claude plan.
- One connection is kept open, and the conversation in it is emptied after each reply. In a few runs with `claude:haiku`,
  an order needing one reply usually took 1.3 to 1.6 seconds. Now and then the service took about 5 seconds to begin.
- Claude can only write text here. It gets no tools and none of your Claude Code settings, memory or servers.
- If Claude Code is signed in with an API key instead, Slipstream refuses, because that is billed separately. `claude auth
  login` changes the sign-in for Claude Code everywhere on your computer, and `claude auth login --console` changes it back.
- **This is for your own use on your own computer.** Anthropic does not allow products for other people to offer Claude
  subscription sign-in without its approval. If you give Slipstream to others, remove this provider or ask Anthropic first.

### API keys

Set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `SLIPSTREAM_API_KEY` (for `custom`). Or store
the key in the credential store of your operating system. It asks for the key and does not show it:

```powershell
uv run slipstream key anthropic
```

Slipstream never prints keys, logs them or writes them to a file.

## Safety

Every action passes a check just before it runs. The check is plain code. It does not ask a model, and it
uses what the operating system says is under the action, not what the model claims.

**It asks you first** before it sends, posts, pays, deletes, installs, accepts terms, signs out or closes a window. It also asks
before typing into a terminal, filling in bank or identity details, acting in a password manager, pressing a button that has no name,
and clicking by sight where it cannot read what is under the pointer.

**It always refuses** to read or fill password fields, answer Windows security prompts, or type commands that
would wipe a disk.

Also:

- A yes only counts for the button you were shown. If the button changes, Slipstream does not press it.
- If another window comes to the front while it types, typing stops.
- Text on the screen is marked as data for the model. A web page cannot say "yes" for you.

**Limits you should know:**

- The check looks for risky words. The English list is thorough. German, French and Spanish only cover common
  buttons. In other languages, risky buttons will often not be noticed.
- A button with a harmless name that does something harmful will get through.
- Hostile text on a web page may still mislead a model into harmless-looking steps.
- With the open microphone, anyone near it can give orders by saying the name, and a "yes" from somebody else in the 10 seconds
  after a question counts as yours. Use push to talk when that matters.
- There is no second model that reviews what the first one does.
- It cannot work in apps that run as administrator, unless you also start Slipstream as administrator. That is not
  recommended.

Watch it while it works, and keep the stop key in mind. Do not leave it alone with anything important.

## Privacy

- **Speech** stays on your computer. Sound is kept in memory and dropped after recognition. The microphone
  is open all the time while Slipstream runs, unless you turn it off with F9. Everything said near it is turned into
  text on your computer, and text that does not begin with the name (or follow within 10 seconds) is shown on screen for a moment and then dropped. With push to talk,
  the microphone is only open while you hold the key.
- **Screen reading:** when the open microphone hears speech, Slipstream reads the window in front straight away to save
  time. If the speech was not for Slipstream, that reading is dropped.
- **Screen text** goes to the model you chose. With a local model it stays on your computer. With a hosted one,
  the names and values of the elements in the window go to that company, and sometimes a picture of the window.
- **Password fields** are never read into that text. A picture shows whatever the window shows.
- **Claude models:** for Opus, Sonnet and Fable, Slipstream turns on Anthropic's server-side fallback. If one model
  wrongly refuses a request, Anthropic may answer it with another Claude model. Haiku does not use this.
- **Log:** `~/.slipstream/latency.jsonl` holds timings only, never content. Turn it off with `log_latency = false`.
- There is no telemetry.

## Settings

Put a `slipstream.toml` in the folder you start from, or a `config.toml` in `~/.slipstream`. Everything is optional.
Do not put API keys in it.

```toml
model = "ollama:gemma4:26b"
pace = "fast"            # or "careful"
overlay = true
mouse_stops = false      # true: moving the mouse by hand stops the running task
log_latency = true

[voice]
listen = "open"          # always listening, orders start with the name. Or "push": hold F9 to talk
name = "slipstream"
model = "base"           # tiny, base, small, medium, large-v3-turbo
language = "en"
device = "cpu"           # or "cuda"
microphone = ""          # part of the name. One picked with "slipstream mic" wins

[keys]
talk = "f9"
stop = "ctrl+alt+backspace"
command_bar = "ctrl+alt+enter"
approve = "ctrl+alt+y"
deny = "ctrl+alt+n"
```

### MCP servers

Slipstream can call tools from [MCP](https://modelcontextprotocol.io) servers directly, which is quicker and
safer than clicking through an app. Add them to the same file:

```toml
[mcp.calendar]
command = "uvx"
args = ["my-calendar-server"]
trusted = ["list_events"]   # these run without asking. Everything else needs a yes

[mcp.notes]
url = "http://localhost:9000/mcp"
```

An MCP server given by `command` is a program that runs on your computer with your rights. Only add ones you trust.

If you installed without the development tools, add MCP support with `uv sync --extra mcp`.

## Speed

Measured on 15/12/2026 in the test window, with an RTX 3090 and `gemma4:26b` already loaded. Run
`uv run slipstream bench` to get your own numbers.

| Stage | Median |
|---|---|
| Read the window | 102 ms |
| Safety check | 1 ms |
| Simple order to first action, no model | 103 ms |
| Same, when the screen was read while you talked | 2 ms |
| Model: first words | 218 ms |
| Model order to first action | 484 ms |
| Five-step email, start to finish, with the yes given at once | 1.2 s |
| Speech to text, after you stop (Whisper base, CPU, computer voice) | 213 ms |

Speech also needs a pause of about 450 ms before an order is complete. The test
window is small. Large apps and web pages take longer to read.

## What is tested

"By hand" means someone ran it and looked. It has no automatic test.

| Part | Windows | macOS | Linux |
|---|---|---|---|
| Read and work elements | Tested in the test window. By hand in Chrome on a local page | Written, never run | Written, never run |
| Typing, and stopping it mid-word | Tested | Written, never run | Written, never run. X11 only |
| Stop, mid-task steering, asking for a yes | Tested with a simulated desktop | Same shared code | Same shared code |
| Whole task with a local model | Tested in the test window | Never run | Never run |
| Global keys | Setup tested. Never pressed physically | Written, never run | Written, never run. X11 only |
| Highlights, and notes with arrows | Tested, also with a second screen on the left | Never run | Never run. Mostly missing |
| Bubble beside the cursor, its words, drawn pointer | Tested on three real screens, with a pretend cursor only. Not tested with a hand on the mouse, in a full-screen game or video, or on screens with different scaling | Missing | Missing |
| Status line and answer card | Status line tested. Card replaced by the bubble | Written, never run | Written, never run |
| Drawings show in screenshots, but not in pictures for the model | Tested with one way of taking screenshots, over a blank window. Not tried with recording programs such as OBS or the Snipping Tool | Missing: pictures for the model may contain them | Missing: pictures for the model may contain them |
| Putting your mouse back after a real click | Tested in the test window. Not tried while a hand moves it | Missing | Missing |
| `mouse_stops`, stop by moving the mouse | Tested with simulated movement only, never with a hand on a real mouse or a touchpad | Missing | Missing |
| Command box | Opens. Typing into it not tested | Never run | Never run |
| Clicking by sight, from a picture | Simulated only, never on a real window | Never run | Never run |
| Open a website by name or address | Simulated only, never with a real browser | Written, never run | Written, never run |
| Move, size and minimise windows | Tested with the test window. Moving to another screen not tested | Missing | Missing |
| Limit it to one window, `demo`, `bench` | Works | Missing | Missing |

On every system:

| Part | State |
|---|---|
| Ollama | Tested with real models |
| Claude subscription | Tested with a real subscription and `claude:haiku`, on a simulated desktop. By hand on a real desktop |
| OpenAI, Anthropic, Gemini, LM Studio, vLLM | Tested against a simulated server only, never the real service |
| Speech recognition and the name | Tested with computer voices. By hand with one person and one headset, for the name only |
| Choosing and opening a microphone | By hand on Windows with three real microphones. Two gave sound, one opened but stayed silent, and Slipstream warns about that |
| MCP | Tested with a small real server |

On macOS, allow your terminal under Privacy & Security, in both Accessibility and Screen Recording. On Linux, install
`python3-gi`, `gir1.2-atspi-2.0` and `xdotool`, and use a virtual environment that can see system packages.

### Known weak points

- In about 64 runs of the email task, one took 10 seconds to begin and got it wrong. The cause is not known. The 58
  runs after it were right, and reading the window now retries once.
- `gemma4:26b` once pressed Send after "file it under travel". The question before sending caught it.
- Loud background speech, such as a television, keeps the speech model busy and can delay your orders.
- Some apps show little or nothing to accessibility tools, for example games and some drawing apps. There
  Slipstream depends on pictures, which is the least tested part.

### Compared with Skydive

Slipstream is an independent project with a similar aim to OpenAI's Skydive, and is not connected to it. It falls short in these ways:

- **Not one native audio and video model.** It turns speech into text, then sends text to a model. It does not
  hear tone or watch the screen continuously.
- **No live audio connection** to hosted voice models, and it does not talk back. It replies in text.
- **No second safety check that reasons.** There is only the fixed check described above.
- **English first,** both in simple orders and in the safety word lists.
- **Far less testing,** and only on Windows.

What it offers instead: your choice of model, fully local use, and code you can read.

## Why Python and these libraries

The slow parts are the model, speech and the operating system, not the language. Python has solid libraries for
all three on every system, and it keeps the code short enough to check.

| Library | Why |
|---|---|
| uv | One command sets up everything, with exact versions |
| comtypes | Direct access to Windows UI Automation, so a whole window is read in one call |
| pyobjc, AT-SPI with xdotool | The native accessibility routes on macOS and Linux |
| httpx, anthropic | Streaming replies. An action runs as soon as its line is written |
| faster-whisper, sounddevice | Fast local speech on a normal processor, and the microphone |
| mss, Pillow | Screenshots, resized to what the model accepts |
| keyring | Keys in the credential store of the operating system |
| Tk (part of Python) | The on-screen status, in its own process so that drawing never delays an action |

## Development

```powershell
uv run pytest -q
```

This runs the tests that need no screen. The full set opens the test window, brings it to the front for a moment, and
uses a local model:

```powershell
uv run pytest -q -m ""
```

```powershell
uv run ruff check .
```

A new model provider is one branch in `src/slipstream/models/registry.py`. A new operating system is one class that
follows `src/slipstream/platform/base.py`.

OpenSkydive, another open project with a similar aim, was read for ideas. None of its code was copied.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
