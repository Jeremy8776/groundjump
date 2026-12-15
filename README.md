# Groundjump

Talk to your computer and it works the app in front of you, live. You can use almost any model,
including one that runs on your own machine.

Groundjump reads the screen through the accessibility tree, the same list of buttons and fields that
screen readers use. It only asks for a picture when that list is not enough. This makes it fast, and it
makes the safety check more reliable, because the check sees the real name of a button.

**Status: early version, Windows first.** It has been used on one Windows 11 computer. The macOS and Linux parts are
written, and the shared code is tested on those systems automatically, but nobody has used it there yet. See [What is tested](#what-is-tested).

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
to download a speech model. Press Enter to keep what is suggested. `uv run groundjump setup` asks them again.

**Give it your own name** at any time: say or type `can I call you Jarvis?`. It remembers the name, also after a restart.

It works on your real desktop, in the window behind the terminal. Say or type an order, for example:

- `open Gmail`, `open bbc.co.uk`, `open Notepad`
- `put this on the left half`, `move Chrome to my left screen`, `minimise this`, `make it full width`
- `what screens do I have?`, `put this on the right half of screen 2`
- `scroll down`, `press Save`, `set subject to lunch`
- `write Andrew an email about lunch on Friday and send it`

Only the last one needs a model. The others are carried out at once. Groundjump asks before it presses Send. Answer
`yes` or `no`. You can correct it while it works: "no, the other one". Type `quit` to leave.

To try it without touching your own windows, use `uv run groundjump demo`. It opens a small test window, and Groundjump
can see and touch only that.

### On screen

- **A bubble** lives beside your cursor: a small droplet with eyes. It trails your mouse, shows by movement and colour
  what Groundjump is doing, and dozes off when there is nothing to do. It fades while you drag, or when an app hides the
  cursor, unless it has something to tell you. With "Animation effects" off in Windows, it no longer hops, wobbles or blinks.
- **Its words** appear next to it: what it is doing, its questions and its answers. When there is something to read, it
  stands still. It steps aside when your cursor wants that place, and follows once your cursor rests far away.
- **What it heard you say** is shown in quotes, in thin grey letters on a fainter shape, so it does not look like an answer. It goes as
  soon as Groundjump acts, asks or answers.
- **A green pointer** leaves the bubble, glides to each button or field Groundjump works on, and a ring shows each click. It is only a
  drawing: clicks go through it, and the work never waits for it. Afterwards it goes back into the bubble.
- **While the model takes its time,** the bubble says what it is waiting for and how long: `Waiting for ...`, `Writing the next step` or
  `Planning the next line to draw`. A line is only drawn once it is complete.
- **Your own mouse stays yours.** You can go on using it while Groundjump works. Most steps do not touch it. Some apps only
  react to a real click or wheel turn. Then Groundjump borrows your mouse for about a twentieth of a second, longer for
  scrolling and dragging, and puts it back. Typing key by key still needs its window in front.
- **Answers** are shown larger. Say or type `bigger`, `make that smaller` or `hide that`. An answer goes away by itself,
  later for longer text. Without one on screen, these words are ordinary orders, so `hide this` then minimises the window.
- **Text size.** `make your text bubble bigger`, `your text is too small` or `I can't read your text` works at any time, with
  or without an answer on screen. It changes all its words, needs no model, and stays for the next start.
- **Notes** point to their element with an arrow, for example after `show me where to change my password`. `hide the
  notes` clears them.
- **Drawings on the screen.** `draw a tree`, `circle the total`, `underline when I have to pay`, `draw a box around Save`. The
  green pointer becomes a pen and draws over your apps. It is only ink on the glass: the apps do not receive it, and clicks go through.
  A picture goes to a free place: beside your text, or else on another screen. Say where to choose yourself: `in the top right
  corner`, `on my second screen`, `on top of this photo`.
  `clear the drawing` wipes it off. Circles also go away after 20 seconds and pictures after 2 minutes. A drawing does not
  move along when you scroll. How good a picture looks depends on the model: small local ones draw very simply.
- **Drawings in an app** are something else. `draw a house in Paint` or `sketch a cat with the brush` uses the tools of that app
  and moves the real mouse over its canvas, so the drawing becomes part of your file. Your words decide which of the two it is:
  naming an app, a canvas or a brush means the app, `on my screen` means the screen. When you only say `draw a house` with a drawing
  app in front, Groundjump asks once and remembers the answer until you quit. Without one in front, it draws on the screen.
- **Optional: stop by moving the mouse.** With `mouse_stops = true` in the settings, moving your mouse stops the running
  task. Small knocks do not count, and neither does moving it while Groundjump waits for your yes or your answer.

### Several screens

Groundjump knows how many screens there are, where each one is, which is the main one and which one your window is on, and tells
the model too. `what screens do I have?` lists them. You can name a screen by its side (`left`, `right`, `top`, `bottom`, `middle`), by shape
(`portrait`), by size (`biggest`), as `main` or `other`, or by number. The main screen is 1 and the others follow from left to right. These
can differ from the numbers in the Windows settings. If a name fits no screen or more than one, it says so and lists them.

The screens are looked up again for every order, so you can plug one in or remove it meanwhile. Drawings on the screen are wiped
then. This works only on Windows. On macOS and Linux, Groundjump does not know the screens and cannot move windows.

### What is on which system

The bubble, the pointer and the drawings exist only on Windows. On macOS and Linux, a status line at the bottom of the screen and an
answer card beside the window take their place.

Groundjump does not work on **Wayland**, where programs may not press keys or read the screen for you. On Linux, log in to an X11 session.
Waiting until your own hands are still (see [Safety](#safety)) works only on Windows.

All of this shows up in your screenshots and screen recordings. Only the pictures Groundjump takes for its own model
leave it out, on Windows. For each of those pictures, the drawings are missing from a recording for about 25 ms, which is
one or two frames. You do not see that on the screen itself. Most orders need no picture.

### Voice

Speech is recognised on your own computer, with Whisper. The first start offers to download a model. To do that later:

```powershell
uv run groundjump voice-setup --size small
```

Groundjump uses the best model that is installed and quick enough on your computer. With an
NVIDIA card that is `large-v3-turbo` (1.6 GB), otherwise `small` (485 MB). Thirty orders in three British computer
voices, on a Ryzen 9 9950X3D and an RTX 3090:

| Model | Wrong words, clean | Wrong words, loud noise and echo | Time |
|---|---|---|---|
| `base`, processor | 3% | 76% | 0.2 s |
| `small`, processor | 0% | 35% | 0.8 s |
| `large-v3-turbo`, NVIDIA card | 0% | 31% | 0.13 s |

The card needs the cuBLAS library of CUDA 12. On Windows, the copy that comes with Ollama is enough. Without it,
Groundjump uses the processor.

Groundjump then listens all the time. Start with its name: **"Groundjump, press New Game"**. For 10 seconds after
each order, and after it asks you something or finishes a spoken task, you can leave the name out. What you say can
also change a task that is already running. "Stop" always works, with or without the name, also as "stop stop stop" or "okay, stop please".
After a stop, "continue" or "carry on" goes on with the same order.
"Thank you", "okay" and the like are not orders and do not interrupt anything, but "yeah" and "okay" do answer a question.

**You can pause in the middle of a sentence.** Groundjump looks at the words so far. A complete simple order, such as "scroll
down", runs at once. After half a sentence, such as "put this on the" or "could you", it waits up to 2.5 seconds longer and shows what it
has heard. A single word that is no order waits as long, because it is often the misheard start of one: "draw a" can arrive as "Jewelry".
Other requests get 0.4 seconds more. "No, open Notepad" after half a sentence starts over. When you go on, it recognises the whole sentence again as one.

Press **F9** to turn the microphone off and on. The bubble tells you which it is.

**Choose a microphone:**

```powershell
uv run groundjump mic
```

This lists your microphones and remembers the one you pick. You can also change it while Groundjump runs: type `mic`
to see the list, then for example `mic 2`, or `mic default` to follow the system. `--mic` sets one for a single run.

If your microphone is unplugged, Groundjump says so and looks for it, or for the default one, until sound comes in again.

**If it does not react,** run this and talk for 20 seconds. It shows how loud you are, what it heard, and whether it
caught the name. No order is carried out:

```powershell
uv run groundjump mic test
```

If it keeps mishearing the name, give it an easier one: `can I call you ...`.

**If it misunderstands your accent,** install a larger model and compare. This shows what each installed model makes of
the same words, and how long it takes:

```powershell
uv run groundjump mic compare
```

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

If the stop key is already used by another program, Groundjump does not start.

### Other commands

| Command | What it does |
|---|---|
| `uv run groundjump setup` | Asks for the name, model, microphone and speech model again |
| `uv run groundjump doctor` | Shows which models, keys, microphone and speech model it found |
| `uv run groundjump bench` | Measures speed in the test window |
| `uv run groundjump inspect` | Shows how well it can read the window behind the terminal. Add `--text` to list the elements |
| `uv run groundjump --order "scroll down"` | Carries out one order, then leaves |

## Choose a model

```powershell
uv run groundjump model
```

This lists what you can connect to on this computer and remembers the one you pick. You can also name one directly, for
example `uv run groundjump model claude:haiku`, or use `--model` for a single run. Without a choice, Groundjump uses the
largest suitable Ollama model that fits your graphics card. It never chooses an online service by itself, even when a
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
- **No model at all:** simple orders still work, such as "open YouTube", "press Save", "scroll down" and "undo".

Two options help: `--effort` sets how hard the model thinks, and `--pace careful` shows each step and looks
at the screen again after it.

### Your Claude subscription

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
  For harder orders Haiku thinks first, which adds about 0.5 to 1.5 seconds to a reply. No setting was found that turns this off.
- Claude can only write text here. It gets no tools and none of your Claude Code settings, memory or servers.
- If Claude Code is signed in with an API key instead, Groundjump refuses, because that is billed separately. `claude auth
  login` changes the sign-in for Claude Code everywhere on your computer, and `claude auth login --console` changes it back.

### API keys

Set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GROUNDJUMP_API_KEY` (for `custom`). Or store
the key in the credential store of your operating system. It asks for the key and does not show it:

```powershell
uv run groundjump key anthropic
```

Groundjump never prints keys, logs them or writes them to a file.

## Safety

Every action passes a check just before it runs. The check is plain code. It does not ask a model, and it
uses what the operating system says is under the action, not what the model claims.

**It asks you first** before it sends, posts, pays, deletes, installs, accepts terms, signs out, or closes a window or an app (not a browser tab). It also asks
before typing into a terminal, filling in bank or identity details, acting in a password manager, pressing a button that has no name,
clicking by sight where it cannot read what is under the pointer,
and drawing with the mouse in an app that is not known as a drawing app.

**It always refuses** to read or fill password fields, answer Windows security prompts, or type commands that
would wipe a disk.

Also:

- A yes only counts for the button you were shown. If the button changes, Groundjump does not press it.
- If another window comes to the front while it types, typing stops. A click by position is refused when another app covers that place.
- On Windows it waits for a short moment without input from you before it types or moves the mouse, so that your input and its own do not mix.
- Text on the screen is marked as data for the model. A web page cannot say "yes" for you.

**Limits you should know:**

- The check looks for risky words. The English list is thorough. German, French and Spanish only cover common
  buttons. In other languages, risky buttons will often not be noticed.
- A button with a harmless name that does something harmful will get through.
- Hostile text on a web page may still mislead a model into harmless-looking steps.
- A misled model could also draw something misleading over a window. Clicks go through drawings to the app below, so say
  `clear the drawing` before you click on something that is covered.
- With the open microphone, anyone near it can give orders by saying the name, and a "yes" from somebody else in the 10 seconds
  after a question counts as yours. Use push to talk when that matters.
- There is no second model that reviews what the first one does.
- It cannot work in apps that run as administrator, unless you also start Groundjump as administrator. That is not
  recommended.

Watch it while it works, and keep the stop key in mind. Do not leave it alone with anything important.

## Privacy

- **Speech** stays on your computer. Sound is kept in memory and dropped after recognition. The microphone
  is open all the time while Groundjump runs, unless you turn it off with F9. Everything said near it is turned into
  text on your computer, and text that does not begin with the name (or follow within 10 seconds) is shown on screen for a moment and then dropped. With push to talk,
  the microphone is only open while you hold the key.
- **Screen reading:** when the open microphone hears speech, Groundjump reads the window in front straight away to save
  time. If the speech was not for Groundjump, that reading is dropped.
- **Screen text** goes to the model you chose. With a local model it stays on your computer. With a hosted one,
  the names and values of the elements in the window go to that company, and sometimes a picture of the window.
- **Finding a place to draw:** Groundjump takes a picture of the screen, also of other windows on it, and of your other screens
  when there is no room. It only looks for empty parts. The picture stays in memory, goes to no model and is dropped at once.
- **Keys, card numbers and one-time codes** in that text reach an online model as `[hidden]`, when they look like one. This is a net with
  holes: a secret in an unusual form goes through, and pictures still show everything.
- **Clicking by sight:** how a model writes down a place is kept in `~/.groundjump/pointing.json`, with its name. Nothing from your screen is in it.
- **Password fields** are never read into that text. A picture shows whatever the window shows.
- **Claude models:** for Opus, Sonnet and Fable, Groundjump turns on Anthropic's server-side fallback. If one model
  wrongly refuses a request, Anthropic may answer it with another Claude model. Haiku does not use this.
- **Log:** `~/.groundjump/latency.jsonl` holds timings, the kinds of steps (such as `click` or `paint`, and whether they worked) and the
  place in the program where an error came from. It never holds what you said, wrote or had on your screen. Turn it off with `log_latency = false`.
  If the overlay fails to draw something, `overlay-problems.txt` beside it gets the kind of error and the place, nothing else.
- There is no telemetry.

## Settings

Put a `groundjump.toml` in the folder you start from, or a `config.toml` in `~/.groundjump`. Everything is optional.
Do not put API keys in it.

```toml
model = "ollama:gemma4:26b"
pace = "fast"            # or "careful"
overlay = true
mouse_stops = false      # true: moving the mouse by hand stops the running task
log_latency = true

[voice]
listen = "open"          # always listening, orders start with the name. Or "push": hold F9 to talk
name = "Groundjump"      # a name you gave by asking wins
model = ""               # tiny, base, small, medium, large-v3-turbo. Empty: the best one installed
language = "en"
device = "auto"          # or "cpu", "cuda" for an NVIDIA card
microphone = ""          # part of the name. One picked with "groundjump mic" wins

[keys]
talk = "f9"
stop = "ctrl+alt+backspace"
command_bar = "ctrl+alt+enter"
approve = "ctrl+alt+y"
deny = "ctrl+alt+n"
```

### MCP servers

Groundjump can call tools from [MCP](https://modelcontextprotocol.io) servers directly, which is quicker and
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

Measured on 15/12/2026 in the test window, with an RTX 3090 and the model already loaded. Run
`uv run groundjump bench` to get your own numbers. All times are medians.

| Stage | `gemma4:26b` | `qwen3.6` |
|---|---|---|
| Read the window | 58 ms | 60 ms |
| Simple order to first action, no model | 60 ms | 61 ms |
| Same, when the screen was read while you talked | 2 ms | 2 ms |
| Model: first words | 230 ms | 275 ms |
| Model order to first action | 436 ms | 578 ms |
| Five-step email, start to finish, with the yes given at once | 1.1 s, 5 of 5 right | 3.1 s, 4 of 5 right |
| Speech to text, after the sound ends (Whisper large-v3-turbo on the card, computer voice) | 117 ms | 297 ms |

The speech model shares the card with the language model, which is probably why it is slower beside the larger one.

**Clicks.** The test window writes down every press, and that record decides what was right:

| Test | `gemma4:26b` | `qwen3.6` |
|---|---|---|
| Nine buttons in an order known in advance | 782 per minute, 18 of 18 right | 185 per minute, 18 of 18 right |
| One button pressed until the window says Finish, no model needed after the order | 517 per minute, 40 of 40 right | 455 per minute, 40 of 40 right |
| Read which button is next, press it, read again: 10 rounds of 20 | 6 rounds finished, 4 stopped early. 5 wrong presses. 44 right per minute | 9 rounds finished, 1 stopped early. 4 wrong presses. 79 right per minute |
| Find a button in a picture only, 24 orders | 21 right, 0 wrong, 3 missed, 1.6 s each | 21 right, 0 wrong, 3 missed, 2.5 s each |

How to read this:

- Other projects give a figure such as 300 clicks per minute. With `gemma4:26b` the first two rows are above that, but the tasks are not the same, so
  this is no direct comparison. Where the model must think before every press, Groundjump is **far below** it.
- "Read which button is next" is the hardest for small local models. In a round that fails, the model loses its place, presses
  Start again or repeats itself, and Groundjump stops it. The results differ a lot from run to run, and `bench` plays only
  two rounds, so your own figure can be anything from none to all. Another 10 rounds with `gemma4:26b`, an hour earlier, were all
  finished without a wrong press, and two later ones were finished with 70 wrong presses. `gemma4:latest` and `llama3.1:8b` finished no round when last
  measured, before the latest changes.
- The window shows its Next button only during the second test, and hides Start next during the third. With that button
  visible, models also pressed it and so left the game.
- It is one small window on one computer. Large apps and web pages take longer to read. No hosted model was measured.

**Pauses in speech** come on top. After a complete simple order it waits 300 ms, less for "stop", and otherwise 450 ms, plus 400 ms for longer
requests. On the card, recognition happens inside that pause. The risk: if you hesitate for 300 to 450 ms in "press Save ... as", "press Save"
runs. Going on after a pause costs one more recognition.

## What is tested

"By hand" means someone ran it and looked. It has no automatic test.

| Part | Windows | macOS | Linux |
|---|---|---|---|
| Read and work elements | Tested in the test window. By hand in Chrome on a local page | Tested on an imitation of the system only, never on a Mac | Tested in one GTK 3 window on a virtual X11 screen with Openbox. Not tried: GNOME, KDE, Qt, Firefox, Chromium. Popup menus are not read |
| Typing, and stopping it mid-word | Tested | Imitation only | Tested in the same window. X11 only |
| Stop, mid-task steering, asking for a yes | Tested with a simulated desktop | Same shared code | Same shared code |
| Whole task with a local model | Tested in the test window | Never run | Never run |
| Global keys | Setup tested. Never pressed physically | Written, never run | Written, never run. X11 only |
| Highlights, and notes with arrows | Tested, also with a second screen on the left | Never run | Never run. Mostly missing |
| Bubble beside the cursor, its words, drawn pointer | Tested on three real screens, with a pretend cursor only. Not tested with a hand on the mouse, in a full-screen game or video, or on screens with different scaling | Missing | Missing |
| Status line and answer card | Status line tested. Card replaced by the bubble | Written, never run | Written, never run |
| Drawings show in screenshots, but not in pictures for the model | Tested with one way of taking screenshots, over a blank window. Not tried with recording programs such as OBS or the Snipping Tool | Missing: pictures for the model may contain them | Missing: pictures for the model may contain them |
| Drawing pictures, circling and underlining | Tested over a window of the test, and with `gemma4:26b` on a simulated desktop. Not yet used in everyday work | Missing | Missing |
| Putting your mouse back after a real click | Tested in the test window. Not tried while a hand moves it | Missing | Missing |
| `mouse_stops`, stop by moving the mouse | Tested with simulated movement only, never with a hand on a real mouse or a touchpad | Missing | Missing |
| Pauses, "stop" in other words, chatter | Tested with written text and made-up sounds, not yet with a real voice. A lost microphone only simulated, nobody has pulled one out | Same shared code | Same shared code |
| Command box | Opens. Typing into it not tested | Never run | Never run |
| Clicking by sight, from a picture | Tested in the test window with two local models, never in a real app | Never run | Never run |
| Open a website by name or address | Simulated only, never with a real browser | Written, never run | Written, never run |
| Move, size and minimise windows | Tested with the test window, also to a portrait screen on the left and a third one on the right. All at 100%, so moving between screens with different scaling is written but untested | Missing | Missing |
| Knowing the screens, and naming one | Tested on three real screens. Screens above each other, other scaling and a removed screen only simulated. Nobody has pulled out a real cable yet. The bubble's size follows the scaling of the main screen only | Missing | Missing |
| A free place for drawings | Tested on made-up pages, and by reading the test window. Not yet used over real apps. Text in very pale colours may count as empty | Missing | Missing |
| Drawing inside an app | The mouse was tested on a canvas of the test, not in Paint or any real drawing app. With `gemma4:26b` on a simulated Paint, it picked the right way to draw, but sometimes stopped before the picture was finished. In PhotoCraft it once took four minutes. Pictures now come by themselves, long replies are cut and lines are drawn about twice as fast, but that was only tested on simulated apps | Missing | Missing |
| Limit it to one window, `demo`, `bench` | Works | Missing | Missing |

On every system:

| Part | State |
|---|---|
| Shared code | Unit tests run on Windows, macOS and Linux for every change |
| Own name, first start | Tested automatically. The questions were not yet tried by a new user |
| Ollama | Tested with real models |
| Claude subscription | Tested with a real subscription and `claude:haiku`, on a simulated desktop. By hand on a real desktop |
| OpenAI, Anthropic, Gemini, LM Studio, vLLM | Tested against a simulated server only, never the real service |
| Pauses in a sentence | Tested with made-up sound, and one British computer voice with pauses of 0.8 s. Not yet with a real person |
| Text size | Tested automatically, and with `gemma4:26b` for unusual words |
| Speech recognition and the name | Tested with three British computer voices, clean and with added noise and echo. Not yet measured with a real accent |
| Choosing and opening a microphone | By hand on Windows with three real microphones. Two gave sound, one opened but stayed silent, and Groundjump warns about that |
| MCP | Tested with a small real server |

The last changes for Linux, among them the check for a covering window, have only been tested on an imitation of the screen so far.

On a Mac, `uv run python -m groundjump.platform.macos_check` checks the basics in a minute.

On macOS, allow your terminal under Privacy & Security, in both Accessibility and Screen Recording. On Linux, install
`python3-gi`, `gir1.2-atspi-2.0` and `xdotool`, and use a virtual environment that can see system packages.

### Known weak points

- Two blank windows, "tk" and "TtkMonitorWindow", were once seen on the desktop. They belong to Tk and should stay hidden. Windows is now told
  never to draw them, but what showed them is not known.
- In about 64 runs of the email task, one took 10 seconds to begin and got it wrong. The cause is not known. The 58
  runs after it were right, and reading the window now retries once.
- `gemma4:26b` once pressed Send after "file it under travel". The question before sending caught it.
- The test window sometimes stops answering for 14 seconds or longer while a model plays the click games. Once it did not come back within the 20 seconds
  that Groundjump waits. Graphics card and memory were not full. The cause is not known, nor whether real apps can do the same.
- Loud background speech, such as a television, keeps the speech model busy and can delay your orders.
- Some apps show little or nothing to accessibility tools, for example games and some drawing apps. There
  Groundjump depends on pictures, which is the least tested part.

### Compared with Skydive

Groundjump is an independent project with a similar aim to OpenAI's Skydive, and is not connected to it. It falls short in these ways:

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

A new model provider is one branch in `src/groundjump/models/registry.py`. A new operating system is one class that
follows `src/groundjump/platform/base.py`.

OpenSkydive, OpenDive and OpenSky, other open projects with a similar aim, were read for ideas. None of their code was copied.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
