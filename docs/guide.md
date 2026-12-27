# Using Groundjump

[Back to the README](../README.md)

## On screen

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
  `Planning the next line to draw`. A line is only drawn once it is complete. Before its first answer a local model often has to be loaded,
  and then it says `Loading ...`.
- **Your own mouse stays yours.** You can go on using it while Groundjump works. Most steps do not touch it. Some apps only
  react to a real click or wheel turn. Then Groundjump borrows your mouse for about a twentieth of a second, longer for
  scrolling and dragging, and puts it back. Typing key by key still needs its window in front.
- **Answers** are shown larger. Say or type `bigger`, `make that smaller` or `hide that`. An answer goes away by itself,
  later for longer text. Without one on screen, these words are ordinary orders, so `hide this` then minimises the window.
- **Text size.** `make your text bubble bigger`, `your text is too small` or `I can't read your text` works at any time, with
  or without an answer on screen. It changes all its words, needs no model, and stays for the next start.
- **Long texts.** A question or an answer that is too long for the screen gets smaller letters first. If that is not enough, it ends with
  `It goes on. The terminal shows all of it`.
- **Typing an order.** Ctrl+Alt+Enter opens a box beside the bubble. A running task takes no new step while you write, and what you send goes before the step that waited. It goes
  on when nothing in the box has changed for a minute. When another window comes to the front, the box closes, and what you typed is there again at the
  next opening. Esc closes and empties it, and also stops a running task.
- **A question** says how you can answer it now. With the microphone off, it names the keys and tells you where to type yes or no.
  With `question_sound = true` in the settings, the usual sound of your system plays as well.
- **If the bubble stops,** Groundjump starts it again once, and a question that is still open shows again. After a second time, everything is
  only shown in the terminal. `uv run groundjump doctor` shows what the last problem was.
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
  task. Small knocks do not count, and neither does moving it while Groundjump waits for your yes, your answer or
  [something on the screen](#waiting-for-something).

**It notices what changes.** While you speak and while the model thinks, Groundjump keeps watching the window in front. If a dialog opens
meanwhile, or buttons appear or go, it drops the answer about the old screen and asks the model again, telling it what is new. A clock or
another text that changes does not interrupt it. On a screen that never holds still, it stops doing this after a few times. A window that is slow
to read, such as a long web page, is not watched while the model thinks.

## Several screens

Groundjump knows how many screens there are, where each one is, which is the main one and which one your window is on, and tells
the model too. `what screens do I have?` lists them. You can name a screen by its side (`left`, `right`, `top`, `bottom`, `middle`), by shape
(`portrait`), by size (`biggest`), as `main` or `other`, or by number. The main screen is 1 and the others follow from left to right. These
can differ from the numbers in the Windows settings. If a name fits no screen or more than one, it says so and lists them.

The screens are looked up again for every order, so you can plug one in or remove it meanwhile. Drawings on the screen are wiped
then. This works only on Windows. On macOS and Linux, Groundjump does not know the screens and cannot move windows.

## What is on which system

The bubble, the pointer and the drawings exist only on Windows. On macOS and Linux, a status line at the bottom of the screen and an
answer card beside the window take their place.

Groundjump does not work on **Wayland**, where programs may not press keys or read the screen for you. On Linux, log in to an X11 session.
Waiting until your own hands are still (see [Safety](safety.md)) works only on Windows.

All of this shows up in your screenshots and screen recordings. Only the pictures Groundjump takes for its own model
leave it out, on Windows. For each of those pictures, the drawings are missing from a recording for about 25 ms, which is
one or two frames. You do not see that on the screen itself. Most orders need no picture.

## Orders that need no model

These run at once, also without a model. Said in another way, the same order goes to the model, which takes longer.

| To do this | Say or type |
|---|---|
| Go to a website | `go to YouTube`, `take me to Gmail`, `visit bbc.co.uk`. A window that shows it already comes to the front instead |
| Search | `search the web for ...`, `google ...`, `search YouTube for ...`, `look up ... on Wikipedia` |
| Apps | `open Chrome`, `open the calculator`, `open Chrome browser` |
| Tabs and pages, in a browser | `new tab`, `close this tab`, `reopen the last tab`, `next tab`, `previous tab`, `refresh`, `go back`, `go forward`, `zoom in`, `reset the zoom` |
| Close the window in front | `close this window`, or `close Chrome` when Chrome is in front. It asks first |
| Sound, on Windows | `volume up`, `turn the volume down a bit`, `mute`, `pause the music`, `next song` |
| Text | `type hello`, `type hello and press enter`, `set the subject to Lunch`, `copy this`, `paste it here`, `select everything`, `save this`, `undo twice` |
| Move a slider in the app, on Windows | `set brightness to 40`. The word is the name of the slider |
| Scroll and press | `scroll down a bit more`, `scroll down twice`, `scroll to the bottom of the page`, `keep scrolling`, `press Save`, `press enter twice` |
| Show the desktop, on Windows | `show my desktop` |

- Apps open by the name people use: `open Chrome` finds Google Chrome, and `open Photoshop` finds Adobe Photoshop 2027, not its beta. When a short
  name fits two apps, the model decides.
- After `type`, only words that are clearly text are written as they are. `Type my name`, `type hello in the search box` and `change the title to
  something shorter` go to the model. A question mark at the end stays, a single full stop goes.
- `save` and `go back` press the Save or Back button when there is one on screen. In a browser without a Save button, `save` goes to the model, because
  the key would save the web page as a file.
- A name has to fit. When only "Unsubscribe" or "Chapter 13" is there, `press subscribe` and `press chapter 12` go to the model.
- Two simple orders can be one: `open Chrome and go to YouTube`. If only the first half is simple, it runs at once and the model does the rest.
  An order with "not", "if" or a correction in it goes to the model as a whole, and a button called "Save and close" is never cut in two.
- `search for ...` alone goes to the web only from a browser, and only when the page has no search box of its own. In a mail app it means your mail.
- `google this` goes to the model, because "this" is on your screen and not in your words.
- A slider takes a number on its own scale, and `40%` only when it counts in percent. Otherwise Groundjump does not guess: the model sees the scale and
  works out the number. Without a model, it tells you how far the slider goes.
- `mute` alone goes to the model when the window has a mute button, because in a call that is your microphone. `mute the sound` always means the
  computer.
- `mute`, `pause the music` and `show my desktop` switch back and forth, as the keys on a keyboard do: `unmute` with the sound on turns it off.

## About Groundjump itself

These are about Groundjump and not about the app in front. They work while a task runs and while it asks you something, need no model, and
neither the task nor the question goes away. Say them, type them, or use the box of Ctrl+Alt+Enter.

| Say or type | What it does |
|---|---|
| `help`, `what can I say?` | Shows a few examples |
| `show that again`, `what did you say?` | The last answer or message |
| `what did you do?` | The last steps it took since you started it |
| `microphone off`, `stop listening` | It stops listening. It cannot hear you then, so turn it on with F9 or type `microphone on` |
| `quit`, `close Groundjump` | Stops the running task and ends Groundjump |

- Only the whole order counts. `help Andrew with the form`, `quit Spotify` and `stop listening to this song` go to the app in front, and so does
  `turn off my microphone`, which in a call is the one of the call.
- When it asks which button or word you mean, `help`, `quit` and `exit` alone can be your answer. Then use `what can I say?` or `close Groundjump`.
  In the terminal, `quit` always leaves.
- The list of steps names buttons and fields, not what was typed into them, and says which steps did not work. It is only kept in memory and gone when you quit.

## Waiting for something

`Tell me when the download is finished` or `when the build is done, press Install`: it waits for the words that will show, or for those that will
disappear, for up to 30 minutes at a time and 2 hours in all, without asking the model meanwhile. The bubble says what it waits for. Once you have had time to read
that, only the droplet stays, until there is something new.

- You can go on working in other windows. It keeps reading the window it started in, and never brings one to the front while it waits. It cannot
  read a minimised window. It tells you then, and goes on when the window is back.
- The stop key, "stop" and a new order end it at once. A plain Esc and your mouse do not, because they belong to your own work then.
  With an open microphone, start an order with its name. "Stop" needs no name.
- It can only wait for text that the app shows to Groundjump, not for something in a picture or a video.

## Things it makes

"Make a presentation about bees" or "write a report on last month" is more than one step, so the model first writes a plan with every part.
The bubble tells you how many parts there are, and counts them as they are made. It is not finished while a part is missing or a box still says
"Click to add text". A presentation has 6 to 8 slides, each with 3 to 5 points, unless you say otherwise: `make 3 slides about tea`.

- Say what matters to you in the order, or while it works: `add a slide about prices`. The plan changes with it.
- To be asked only once, say so: `make a presentation about tea end to end, I'll approve it at the end`. It then edits without questions, and
  asks "Are you happy with it?" when it is finished. Say yes, or say what to change. It still asks before it sends, shares or closes something.
- It writes what it knows. Check facts and figures before you use them, above all with a small model.
- Without a subject, it asks for one. `Open a blank presentation` only opens one.

## Voice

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
After a stop or a failure, "continue", "carry on" or "try again" goes on with the same order. "Try again" is only about the last order,
while "continue" can also take up an older one that was not finished. "Again" or "do that again" gives the last order once
more. Anything that needs a yes asks again.
"Thank you", "okay" and the like are not orders and do not interrupt anything, but "yeah" and "okay" do answer a question.
"Don't ask me again" answers one too: it is a yes, and it stops more questions of that kind in that program until you quit. See
[How much it asks](safety.md#how-much-it-asks).

**You can pause in the middle of a sentence.** Groundjump looks at the words so far. A complete simple order, such as "scroll
down", runs at once. After half a sentence, such as "put this on the" or "could you", it waits up to 2.5 seconds longer and shows what it
has heard. A single word that is no order waits as long, because it is often the misheard start of one: "draw a" can arrive as "Jewelry".
Other requests get 0.4 seconds more. "No, open Notepad" after half a sentence starts over. When you go on, it recognises the whole sentence again as one.

**It can start before you finish.** In "open Notepad and then write a poem", Notepad opens while you are still speaking. Only the first step
does this, and only when it opens an app, switches to a window or scrolls, and when your next words show that the step is complete, such
as "and then" or "and press". Everything else waits until you have finished. "Open Notepad, no, ..." does not start early. If you correct
yourself after the step has run, Groundjump carries on from your whole sentence, but it does not close what it opened. "Stop" or the
stop key also drops the rest of the sentence. With `pace = "careful"` nothing starts early.

Press **F9** to turn the microphone off and on. The bubble tells you which it is.

**Choose a microphone:**

```powershell
uv run groundjump mic
```

This lists your microphones and remembers the one you pick. You can also change it while Groundjump runs: type `mic`
to see the list, then for example `mic 2`, or `mic default` to follow the system. `mic off` and `mic on` do the same as F9.
`--mic` sets one for a single run.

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
settings, then hold F9 while you talk. If that key does not work, there is no voice until you choose another. `--listen off`, or `listen = "off"` in the settings, turns voice off.

## Keys

| Key | What it does |
|---|---|
| F9 | Microphone off or on. With push to talk: hold to talk |
| Ctrl+Alt+Backspace | Stop at once |
| Esc | Also stops, but only while a task is running, and not while it [waits for something](#waiting-for-something) |
| Ctrl+Alt+Enter | Open a box to type an order |
| Ctrl+Alt+Y / Ctrl+Alt+N | Yes / no |

If the stop key is already used by another program, or misspelt in the settings, Groundjump does not start. Any other key that does not work is
named at the start and then left out.

## How much it asks

| Start with | What it does |
|---|---|
| `uv run groundjump --permissions ask` | Asks before every risky step |
| `uv run groundjump` | The mode `edits`: one yes covers the ordinary edits in a document, until you quit |
| `uv run groundjump --permissions auto` | No question for those edits, and none for clicks on something it cannot read |

To keep a mode, set `permissions` in the settings. Every mode still asks before it sends, pays, deletes files, installs and more. The
full list is in [Safety](safety.md#how-much-it-asks).

## Other commands

| Command | What it does |
|---|---|
| `uv run groundjump setup` | Asks for the name, model, microphone and speech model again |
| `uv run groundjump doctor` | Checks the settings, and shows which model is used, which models, keys, microphone and speech model it found, and the last problem of the bubble |
| `uv run groundjump model default` | Forgets the model you picked. Then the one in the settings counts, or else the largest that fits |
| `uv run groundjump key openai --delete` | Removes a stored API key |
| `uv run groundjump bench` | Measures speed in the test window. `--runs` sets how often, `--rounds` how many rounds of each click game |
| `uv run groundjump inspect` | Shows how well it can read the window behind the terminal. Add `--text` to list the elements |
| `uv run groundjump --order "scroll down"` | Carries out one order, then leaves. It ends with an error when that did not work |

When something is asked during `--order`, type the answer in the terminal. Started from a script, where nobody can type, it stops at once, or after
two minutes when the bubble is there and you could answer with the keys.

These options work for one run, also with `demo`:

| Option | What it does |
|---|---|
| `--model`, `--base-url`, `--effort` | Another model, the address of its server, and how hard it thinks. See [Models](models.md) |
| `--pace careful` | Shows each step and looks at the screen again after it |
| `--permissions`, `--listen`, `--mic` | As described above |
| `--no-overlay` | No bubble and no drawings. Everything is only shown in the terminal |
| `--config` | Another settings file |

## Settings

Put a `config.toml` in `~/.groundjump`, or name another file with `--config`. Everything is optional. A `groundjump.toml` in the folder
you start from, which earlier versions read, is no longer used.
Do not put API keys in it. Save it as UTF-8, and write `true` and `false` without quotes. A mistake in it is named at the start.

```toml
model = "ollama:gemma4:26b"  # one picked with "groundjump model" wins, until you run "uv run groundjump model default"
base_url = ""            # the address of your own server, for a "custom:" model
effort = ""              # how hard the model thinks, if it supports that
# vision = false         # only if Groundjump is wrong about whether a local model can see pictures
claude_subscription = false  # allow your own Claude plan, see Models
pace = "fast"            # or "careful"
permissions = "edits"    # how much it asks: "ask", "edits" or "auto"
overlay = true
question_sound = false   # true: the system's own sound when a question waits for you
mouse_stops = false      # true: moving the mouse by hand stops the running task
log_latency = true

[voice]
listen = "open"          # always listening, orders start with the name. Or "push": hold F9 to talk. Or "off"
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

## MCP servers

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

Groundjump remembers how each tool describes itself. When that changes, the tool asks again, also a trusted one, and the question
shows what it says now. Your yes makes the new description the known one.

If you installed without the development tools, add MCP support with `uv sync --extra mcp`.
