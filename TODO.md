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
- [ ] Type into the command box.
- [ ] Press the global keys physically.
- [ ] Long pages in Chromium apps other than Edge.
- [ ] Run `uv run groundjump bench --rounds 10` with `gemma4:26b` and `qwen3.6`, then update [docs/speed.md](docs/speed.md).

## Hosted models

- [ ] One short real run each for OpenAI, Anthropic, Gemini, LM Studio and vLLM. So far they ran against a simulated server only.

## Unknown causes

Each needs a reproduction first. Add logging, then find the cause.

- [ ] The test window stops answering for 14 seconds or longer while a model plays the click games.
- [ ] One email run in about 64 took 10 seconds to begin and got it wrong.
- [ ] Two blank Tk windows, "tk" and "TtkMonitorWindow", once showed on the desktop.

## Code that needs hardware to prove

- [ ] macOS: table headers are now read (commit `dd69e72`). Check on a real Mac with `uv run python -m groundjump.platform.macos_check`.
- [ ] GPU detection for AMD and Apple. NVIDIA only today, see `src/groundjump/models/ollama.py`.
- [ ] Linux: read popup menus. Try GNOME, KDE, Qt, Firefox and Chromium.
- [ ] Windows: measure UIA change events in a browser, see `src/groundjump/platform/windows/uia_events.py`.
- [ ] The engine should finish its own actions before it reports done, so `RealBoard.quiet_s` in `src/groundjump/demo/clicks.py` can go.

## Housekeeping

- [ ] Open a PR from `permission-modes` into `main`. It is 10 commits ahead.
- [ ] Check the worktree `.claude/worktrees/bubble-beside-cursor-54bf72` for unmerged work, then remove it.

## Larger ideas

- [ ] A second safety check that reasons, beside the fixed one.
- [ ] Spoken replies.
- [ ] Languages other than English, in simple orders and in the safety word lists.
