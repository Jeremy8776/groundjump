<p align="center">
  <img src="docs/art/banner.svg" alt="Groundjump. Talk to your computer. It presses the buttons. Someone says: press every button. A small droplet jumps on every letter of the name." width="100%">
</p>

Say what you want, and Groundjump presses the buttons and fills in the fields for you, live. You can use almost any model,
including one that runs on your own machine.

<p align="center">
  <img src="docs/art/demo.gif" alt="Animation. Someone says: write Andrew an email about lunch on Friday and send it. A green pointer fills in a mail window. A small droplet beside the mouse asks for a yes before it presses Send." width="100%">
</p>

<p align="center"><sub>An illustration: the window and the timing are made up. The droplet, its words and the green pointer are drawn by the app's own code.</sub></p>

> [!NOTE]
> **Early version, Windows first.** It has been used on one Windows 11 computer. The macOS and Linux parts are written, and the
> shared code is tested on those systems automatically, but nobody has used it there yet. See [what is tested](docs/tested.md).

## Start

You need [uv](https://docs.astral.sh/uv/). It fetches Python and all libraries by itself. On Windows:

```powershell
winget install astral-sh.uv
```

On macOS or Linux:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then, on any system:

```sh
git clone https://github.com/Jeremy8776/groundjump
cd groundjump
uv run groundjump
```

The first start asks four short questions: what you want to call it, which model to use, which microphone, and whether
to download a speech model. Press Enter to keep what is suggested. Type `quit` to leave.

It works on your real desktop, in the window behind the terminal. To try it without touching your own windows, use
`uv run groundjump demo`. It opens a small test window, and Groundjump can see and touch only that.

## What you can say

| To do this | Say or type |
|---|---|
| Open something | `open Gmail`, `go to bbc.co.uk`, `open Notepad` |
| Search the web | `search YouTube for jazz`, `google the weather in London` |
| Work the browser | `new tab`, `close this tab`, `refresh`, `zoom in` |
| Change the sound | `volume up`, `mute the sound`, `pause the music` |
| Move windows | `put this on the left half`, `move Chrome to my left screen`, `minimise this` |
| Work the app in front | `scroll down`, `press Save`, `set subject to lunch` |
| Hand over a whole task | `write Andrew an email about lunch on Friday and send it` |
| Draw on the screen | `circle the total`, `draw a box around Save`, `clear the drawing` |
| Correct it while it works | `no, the other one` |
| Give it your own name | `can I call you Jarvis?` |
| Stop | `stop`, or press Ctrl+Alt+Backspace |

With the microphone open, start with its name: "Groundjump, press Save". Everything in the first six rows needs no model.
Moving windows, sound and drawing on the screen work only on Windows.

The [guide](docs/guide.md) covers voice, microphones, several screens, drawing, keys, commands and settings.

## Meet the droplet

It lives beside your cursor and shows what Groundjump is doing. On Windows only, for now.

<table>
  <tr>
    <td align="center" width="20%"><img src="docs/art/mood-ready.png" width="84" alt=""><br><b>Ready</b></td>
    <td align="center" width="20%"><img src="docs/art/mood-listening.png" width="84" alt=""><br><b>Listening</b></td>
    <td align="center" width="20%"><img src="docs/art/mood-thinking.png" width="84" alt=""><br><b>Thinking</b></td>
    <td align="center" width="20%"><img src="docs/art/mood-working.png" width="84" alt=""><br><b>Working</b></td>
    <td align="center" width="20%"><img src="docs/art/mood-asking.png" width="84" alt=""><br><b>Needs your answer</b></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/art/mood-done.png" width="84" alt=""><br><b>Done</b></td>
    <td align="center"><img src="docs/art/mood-problem.png" width="84" alt=""><br><b>Problem</b></td>
    <td align="center"><img src="docs/art/mood-stopped.png" width="84" alt=""><br><b>Stopped</b></td>
    <td align="center"><img src="docs/art/mood-muted.png" width="84" alt=""><br><b>Microphone off</b></td>
    <td align="center"><img src="docs/art/mood-asleep.png" width="84" alt=""><br><b>Dozing</b></td>
  </tr>
</table>

Your own mouse stays yours. A green pointer leaves the droplet and shows where Groundjump works, and most steps never touch the
real one.

## How it works

Groundjump reads the screen through the accessibility tree, the same list of buttons and fields that screen readers use. It
only asks for a picture when that list is not enough. This makes it fast, and it makes the safety check more reliable, because
the check sees the real name of a button.

<p align="center">
  <img src="docs/art/path.png" alt="You give an order by voice or typed. Groundjump reads the window. A simple order runs at once without a model. For anything else, your model picks the steps. Before every action a safety check in plain code decides: it does it, asks you first, or refuses." width="100%">
</p>

With `gemma4:26b` on an RTX 3090, in the test window, a simple order took 60 ms to its first action and an order for the model
436 ms. [All measurements, and what they do not show](docs/speed.md).

## Choose a model

```powershell
uv run groundjump model
```

This lists what you can connect to on this computer and remembers the one you pick. Groundjump never chooses an online service by
itself, even when a key is set.

| Where it runs | Providers | Key |
|---|---|---|
| On your computer | Ollama, LM Studio, vLLM | none |
| Online | OpenAI, Anthropic, Gemini | needed |
| Your choice | Any OpenAI-compatible server | optional |
| Your own Claude plan | Claude Code | none. Off by default, for personal use only |

`gemma4:26b` works well on a 24 GB card. See [models](docs/models.md) for advice, API keys and
[your Claude subscription](docs/models.md#your-claude-subscription).

## Safety

> [!WARNING]
> Watch it while it works, and keep the stop key in mind: **Ctrl+Alt+Backspace**. Do not leave it alone with anything important.

| | |
|---|---|
| **Asks you first** | Before it sends, posts, pays, deletes, installs, accepts terms, signs out, or closes a window or an app. Also before it opens a web page you did not name, types a command, opens a program, changes a security setting, or fills in bank or identity details |
| **Always refuses** | To read or fill password fields, answer Windows security prompts, or type commands that would wipe a disk |
| **Can miss** | Risky buttons with a harmless name, and many in languages other than English. Hostile text on a web page may still mislead a model into harmless-looking steps |

**Your data.** Speech is recognised on your computer, and there is no telemetry. Text from the window goes to the model you chose: with
a local one it stays on your computer, with a hosted one it goes to that company, and sometimes a picture of the window too.

Read [safety and privacy](docs/safety.md) for the full list of checks and limits.

## More

| Page | What is in it |
|---|---|
| [Guide](docs/guide.md) | The droplet, voice, screens, keys, commands, settings and MCP servers |
| [Models](docs/models.md) | Every provider, advice, API keys, and your Claude subscription |
| [Safety and privacy](docs/safety.md) | What it asks, what it refuses, what it can miss, and where your data goes |
| [Speed](docs/speed.md) | Measurements, and how to read them |
| [What is tested](docs/tested.md) | The state of each part on each system, known weak points, and a comparison with Skydive |

<details>
<summary><b>Why Python and these libraries</b></summary>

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

</details>

<details>
<summary><b>Development</b></summary>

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

A new model provider is one branch in `src/groundjump/models/registry.py`. A new operating system is one class that
follows `src/groundjump/platform/base.py`.

OpenSkydive, OpenDive and OpenSky, other open projects with a similar aim, were read for ideas. None of their code was copied.

The pictures on this page are drawn by the overlay's own code. After a change to the droplet, run `uv run python docs/art/stills.py` and
`uv run python docs/art/demo.py`. They need the free Figtree font, and the second one needs Windows and ffmpeg.

</details>

## Licence

Apache-2.0. See [LICENSE](LICENSE).
