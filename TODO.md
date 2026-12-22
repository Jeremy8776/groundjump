# To do

Open work, written on 18/12/2026. Tick an item when it is proven, and delete it once the docs say so.
[docs/tested.md](docs/tested.md) holds the full state of what is tested.

## Tests on the real desktop

These can move the mouse, so ask Jeremy before each run.

- [ ] Click by sight in a real app, not only the test window.
- [ ] Open a website by name in a real browser, and see the question before an address that was not named.
- [ ] Draw in Paint and in PhotoCraft. One PhotoCraft run took four minutes.
- [ ] Safety questions in real windows: Start menu, the terminal in a code editor, browser downloads, security switches.
- [ ] A real voice with a real accent, for pauses, "stop" in other words, and the name.
- [ ] `mouse_stops` with a hand on a real mouse and on a touchpad.
- [ ] Screens with different scaling: moving windows between them, and the bubble's size.
- [ ] Move a real slider: Windows Settings (`set brightness to 40`), a web page and a classic app. Only a hidden classic slider so far.
- [ ] Type into the command box.
- [ ] Press the global keys physically.
- [ ] Long pages in Chromium apps other than Edge.
- [ ] Run `uv run groundjump bench --rounds 10` with `gemma4:26b` and `qwen3.6`, then update [docs/speed.md](docs/speed.md).

## Pictures

- [ ] Enlarging a part of a picture: see whether `gemma4:26b` asks for it when text is too small, and not when it is not. No real model has used it yet.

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
