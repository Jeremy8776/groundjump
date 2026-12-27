# What is tested

[Back to the README](../README.md)

"By hand" means someone ran it and looked. It has no automatic test.

| Part | Windows | macOS | Linux |
|---|---|---|---|
| Read and work elements | Tested in the test window. By hand in Chrome on a local page. Drop-down lists, slow fields and content of another process (Settings, web views) on made-up elements only | Tested on an imitation of the system only, never on a Mac. Asking Electron apps to show their elements: imitation only | Tested in one GTK 3 window on a virtual X11 screen with Openbox. Not tried: GNOME, KDE, Qt, Firefox, Chromium. Popup menus are not read |
| Typing, and stopping it mid-word | Tested | Imitation only | Tested in the same window. X11 only. Characters that are not on the keyboard, and Caps Lock: on an imitation of a slow app only |
| Stop, mid-task steering, asking for a yes | Tested with a simulated desktop | Same shared code | Same shared code |
| Whole task with a local model | Tested in the test window | Never run | Never run |
| Global keys | Setup tested. Never pressed physically | Written, never run. Does not start when the stop key cannot work: tested with a stand-in only | Written, never run. X11 only. Does not start when the stop key cannot work: tested with a stand-in only |
| Highlights, and notes with arrows | Tested, also with a second screen on the left | Never run | Never run. Mostly missing |
| Bubble beside the cursor, its words, drawn pointer | Tested on three real screens, with a pretend cursor only. Not tested with a hand on the mouse, in a full-screen game or video, or on screens with different scaling. Starting again after its process ends: tested with stand-in processes only | Missing | Missing |
| Status line and answer card | Status line tested. Card replaced by the bubble | Written, never run | Written, never run |
| Drawings show in screenshots, but not in pictures for the model | Tested with one way of taking screenshots, over a blank window. Not tried with recording programs such as OBS or the Snipping Tool | Missing: pictures for the model may contain them | Missing: pictures for the model may contain them |
| Drawing pictures, circling and underlining | Tested over a window of the test, and with `gemma4:26b` on a simulated desktop. Not yet used in everyday work | Missing | Missing |
| Putting your mouse back after a real click | Tested in the test window. Not tried while a hand moves it | Missing | Missing |
| `mouse_stops`, stop by moving the mouse | Tested with simulated movement only, never with a hand on a real mouse or a touchpad | Missing | Missing |
| Pauses, "stop" in other words, chatter | Tested with written text and made-up sounds, not yet with a real voice. A lost microphone only simulated, nobody has pulled one out. "Stop typing" and the like as written text. The stop key in the middle of a sentence, and mute while a microphone changes: simulated only | Same shared code | Same shared code |
| Command box | Opens. Typing into it not tested. Keeping a half-typed order, and holding the task while you type, tested without a window | Never run | Never run |
| Clicking by sight, from a picture | Tested in the test window with two local models, never in a real app | Never run | Never run |
| Open a website by name or address | Simulated only, never with a real browser | Written, never run | Written, never run |
| Everyday orders without a model: searches, tabs, zoom, sound, closing a window | Tested automatically on made-up screens. The keys were never pressed in a real browser or player. Counts ("press enter twice"), a page's own Save and Back buttons, "again" and "try again" likewise | Sound and closing a window are missing. The rest is written, never run | Sound is missing. The rest is written, never run |
| Sliders | A real classic slider tested automatically, in a window that is never shown. By hand on 22/12/2026 in a WPF window and on a web page in Edge, and both heard of every change. A slider that a page draws itself did not move, so the model is then told to try the arrow keys, which is not tested. Not tried in Windows Settings | Listed, but not moved directly | Listed, but not moved directly |
| Move, size and minimise windows | Tested with the test window, also to a portrait screen on the left and a third one on the right. All at 100%, so moving between screens with different scaling is written but untested | Written, never run | Written. Tested on a virtual X11 screen only |
| Opening an app, switching windows | Tested on a made-up desktop. The waits, hung apps, two windows of one app and a default browser that is not on the list were not tried with real apps | Written, never run | Written, never run |
| Waiting until something shows or goes, without a model | Tested automatically with pretend time. Not tried with a real download, in front or behind another window | Imitation only | Imitation only. Not on Wayland |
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
| Safety questions by the name of a button, row or link, and hiding private fields | Tested automatically with over a thousand made-up names. How Outlook, Gmail and other real apps name their rows was not checked |
| Trying again after a busy answer, room for thinking, a wrong server address | Tested against a simulated server only |
| Enlarging a part of a picture | Tested automatically, and with `claude:haiku` on made-up 4K drawings with text 11 pixels high: 10 of 10 numbers and codes read right. With the enlarging switched off, 1 of 6. On smaller windows it read them without. Not tried with a local model |
| Pauses in a sentence | Tested with made-up sound, and one British computer voice with pauses of 0.8 s. Not yet with a real person |
| Text size | Tested automatically, and with `gemma4:26b` for unusual words |
| Starting the first step while you still speak | Tested automatically with made-up sounds, and in the test window with one computer voice and the real speech model, with scrolling as the first step. Opening an app and switching windows early were only tested on a simulated desktop. Not yet with a real person |
| Noticing that the screen changed while the model thinks | Tested automatically on a simulated desktop, with and without events from the system. In the test window, the model was asked again 109 ms after a new button was made to appear, in one timed run. Windows that take longer than 250 ms to read, such as long web pages and chats, are not watched while the model thinks. Not tried in real apps, on macOS or on Linux |
| Saying that a model is loading | Tested automatically, and against a simulated Ollama server. Seen once with `gemma4:26b` while Ollama loaded it |
| Speech recognition and the name | Tested with three British computer voices, clean and with added noise and echo. Not yet measured with a real accent |
| Choosing and opening a microphone | By hand on Windows with three real microphones. Two gave sound, one opened but stayed silent, and Groundjump warns about that |
| Words for Groundjump itself: help, quit, microphone off, "what did you do" | Tested automatically. The sound for a question was never heard |
| MCP | Tested with a small real server |

The last changes for Linux, among them the check for a covering window, have only been tested on an imitation of the screen so far.

On a Mac, `uv run python -m groundjump.platform.macos_check` checks the basics in a minute.

On macOS, allow your terminal under Privacy & Security, in both Accessibility and Screen Recording. On Linux, install
`python3-gi`, `gir1.2-atspi-2.0` and `xdotool`, and use a virtual environment that can see system packages.

## Known weak points

- Very long web pages and chats are read in about half a second, where it used to take 5 or more and could come back empty. Measured on
  17/12/2026 on local test pages in Edge. Not yet tried in other apps built on Chromium. Something visible inside a row of a long list
  whose own place is off screen can be missed.
- The questions before opening a file and before a command in the address bar were checked against a real Explorer window on Windows 11, in
  English and in the Details view. Those for the Start menu, the terminal in code editors, browser downloads and security switches were only tested
  with simulated windows.
- The question before an address you did not name is tested automatically, but not yet in the address bar of a real browser. That a model
  runs in Ollama's cloud is recognised from Ollama's documentation and source, and was only tested against a simulated server.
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

## Compared with Skydive

Groundjump is an independent project with a similar aim to OpenAI's Skydive, and is not connected to it. It falls short in these ways:

- **Not one native audio and video model.** It turns speech into text, then sends text to a model. It does not
  hear tone or see video. It follows the list of elements in the window instead, so it misses what changes only in a picture or a film.
- **It starts less early.** Skydive can click, type and scroll while you are still talking
  ([its documentation](https://learn.chatgpt.com/docs/features/skydive)). Groundjump only runs a first step that is harmless, and only once
  your next words show that it is complete.
- **No live audio connection** to hosted voice models, and it does not talk back. It replies in text.
- **No second safety check that reasons.** There is only the fixed check described above.
- **English first,** both in simple orders and in the safety word lists.
- **Far less testing,** and only on Windows.

What it offers instead: your choice of model, fully local use, and code you can read.
