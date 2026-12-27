# To do

Open work, written on 18/12/2026. Tick an item when it is proven, and delete it once the docs say so.
[docs/tested.md](docs/tested.md) holds the full state of what is tested.

## After the sweep of 27/12/2026

71 improvements were built that day, and reviewed afresh. All of them were tested on made-up screens only. The list itself is in the
history of this file. What is left:

Try on the real desktop, the most useful first:

- [ ] Fill in a web form with several fields in one order. If it stops, `why` in `~/.groundjump/latency.jsonl` now says `set:gone` or
      `set:list_changed`. The cause of the old failures was likely, not proven.
- [ ] "Switch to Word", "Edge" or "Chrome" with two windows of it open, and to a window on another screen.
- [ ] Open an app that is already open, one that is not, and one from the Microsoft Store.
- [ ] Open an email about a payment in Outlook and Gmail: it should not ask. A row or button that sends, pays or deletes should.
- [ ] Type and Enter in Slack or WhatsApp in a browser: it should ask once.
- [ ] "Tell me when the download is finished", with the browser in front, covered and minimised, and with a change of tab.
- [ ] Press the stop key in the middle of a sentence and go on talking. Mute while a microphone is being changed, and watch the
      microphone sign of Windows.
- [ ] Open the command box during a task, type, press Enter or Esc: the keyboard is back in the app.
- [ ] Drop-down lists in Windows Settings, a page that changes a button under the pointer, a hung app, a very long chat.
- [ ] Two Windows Terminal windows, with Groundjump in one of them: an order goes to the window used last.

Still open:

- [ ] A password shown as plain text outside a field still reaches the model, see [docs/safety.md](docs/safety.md).
- [ ] A bubble that freezes but does not end is not noticed.
- [ ] A wait for words that go away does not see the end when the browser moves to a page with another address and title by itself. The user is told, and
      the model looks after 30 minutes. A wait for words that show says nothing while another tab is in front.
- [ ] A chat page that is not known, without a Send button and with a field that does not say what it is for, gets no question at Enter.
- [ ] "Google Translate", "Google News" and "Google Meet" search for that word instead of opening the site.
- [ ] Linux: text with both a Tab and an accent can pause for up to 2 s.
- [ ] `core/engine.py` is at 499 lines: split it before the next change.

Found by the review before the merge of pull request 10, and left for later. None skips a question that it asked before:

- [ ] "Continue" repeats a step that was still running when the stop came: "open Notepad, then press Bold" can open Notepad twice. A step that
      sends asks again. And an order that was waiting runs before the rest of the one that was stopped.
- [ ] Windows: typing is only stopped when another program comes to the front. All Store apps share one, so text for Settings can go on in Calculator.
- [ ] macOS: a key or mouse button stays down when the app in front changes between "down" and "up".
- [ ] A model can write the name of Groundjump's own settings file in two pieces in a "Save as" window, and then Save does not ask.
- [ ] A spoken "okay" does not answer a yes or no question, although the guide says so.
- [ ] After a spoken order about Groundjump itself, talk in the room can steer an order that was typed.
- [ ] An API key is not hidden in an error that a server sends with status 200.

## Tests on the real desktop

These can move the mouse, so ask Jeremy before each run.

- [ ] Click by sight in a real app, not only the test window.
- [ ] Open a website by name in a real browser, and see the question before an address that was not named.
- [ ] Draw in Paint and in PhotoCraft. One PhotoCraft run took four minutes.
- [ ] Safety questions in real windows: Start menu, the terminal in a code editor, browser downloads, security switches.
- [ ] A real voice with a real accent, for pauses, "stop" in other words, and the name.
- [ ] `mouse_stops` with a hand on a real mouse and on a touchpad.
- [ ] Screens with different scaling: moving windows between them, and the bubble's size.
- [ ] Move a slider in Windows Settings, and one that a web page draws itself, such as the volume on YouTube: that needs the arrow keys.
- [ ] Type into the command box.
- [ ] Press the global keys physically.
- [ ] Long pages in Chromium apps other than Edge.
- [ ] Run `uv run groundjump bench --rounds 10` with `gemma4:26b` and `qwen3.6`, then update [docs/speed.md](docs/speed.md).

## Pictures

- [ ] Enlarging a part of a picture: see whether `gemma4:26b` does so when text is too small, as `claude:haiku` does.

## Hosted models

- [ ] One short real run each for OpenAI, Anthropic, Gemini, LM Studio and vLLM. So far they ran against a simulated server only.

## Unknown causes

Each needs a reproduction first. Add logging, then find the cause.

- [ ] The test window stops answering for 14 seconds or longer while a model plays the click games.
- [ ] One email run in about 64 took 10 seconds to begin and got it wrong.
- [ ] Two blank Tk windows, "tk" and "TtkMonitorWindow", once showed on the desktop.

## Code that needs hardware to prove

- [ ] macOS: table headers are now read. Check on a real Mac with `uv run python -m groundjump.platform.macos_check`.
- [ ] GPU detection for AMD and Apple. NVIDIA only today, see `src/groundjump/models/ollama.py`.
- [ ] Linux: read popup menus. Try GNOME, KDE, Qt, Firefox and Chromium.
- [ ] Windows: measure UIA change events in a browser, see `src/groundjump/platform/windows/uia_events.py`.
- [ ] The engine should finish its own actions before it reports done, so `RealBoard.quiet_s` in `src/groundjump/demo/clicks.py` can go.

## Next, from the log of real use

Read on 21/12/2026: 147 orders from 15 and 17/12. The first action came after 3.0 s (median), 3 orders ran without a model, and 43 of
55 orders with an action were finished.

- [ ] Try the new simple orders on the real desktop: searches, tabs, zoom, sound, "close this window". See the list in
      [docs/guide.md](docs/guide.md). Only tested on made-up screens so far.
- [ ] Try two orders joined by "and" on the real desktop: "open Chrome and go to YouTube". Only tested on made-up screens so far.
- [ ] Use it for a day, then read `why` and `model` in `~/.groundjump/latency.jsonl`. Switching windows failed 13 of 23 times, `set` 10 of 33
      and clicks by sight 11 of 32, and the old log did not say why.
- [ ] Make a presentation in the real PowerPoint or Google Slides. Before the plan, Haiku stopped after 3 slides. With it, it made all 5 to 7 parts in
      a pretend editor, sometimes with an empty slide left over. Look for that, and for the design: it only fills in text so far.
- [ ] Compare `gemma4:26b` with `claude:haiku` on the real desktop, for speed and for finished orders.

## Muse Realtime Voice

On hold: it changes speech, which is not what takes the time. Only the first try is built, see `src/groundjump/voice/muse.py`.

- [ ] Run the first try with a real key and write the times down: `uv run groundjump key meta`, then
      `uv run --extra muse python -m groundjump.demo.muse_spike`. About two cents. So far it ran against a pretend server only.

## Housekeeping

- [ ] Old branches whose work is on `main` under other hashes: check each, then delete it here and on GitHub.

## Larger ideas

- [ ] A second safety check that reasons, beside the fixed one.
- [ ] Spoken replies.
- [ ] Languages other than English, in simple orders and in the safety word lists.
