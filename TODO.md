# To do

Open work, written on 18/12/2026. Tick an item when it is proven, and delete it once the docs say so.
[docs/tested.md](docs/tested.md) holds the full state of what is tested.

## Sweep of 27/12/2026

**Approved by Jeremy on 27/12/2026, all of it.** Tick an item when it is fixed and tested. Every item was found by reading or
running the code on made-up screens, never on the real desktop. "Desktop" at the end means that only a real desktop, Mac or Linux
computer can prove the fix.

Each group is one agent's job, and no two agents that work at the same time change the same file. Round 1: A, C, E, F, G, H, I.
Round 2: B, D. Round 3: J.

### A. Safety check

- [ ] **1. High.** Other spellings of a key skip the question. `shift+del` deletes a file and `control+w` closes a window unasked, while
      `shift+delete` and `ctrl+w` ask. One shared list of key names, used before every rule.
- [ ] **2. High.** Buttons that pay, install or lose work do not ask: "Confirm order", "Complete order", "Add extension", "Enable Content",
      "Leave" and "No" beside unsaved changes.
- [ ] **3. High.** A link of more than six words never asks, even "Buy now with 1-Click for £24.99".
- [ ] **4. Medium. This removes questions.** Opening ordinary things asks for a yes: an email about a payment, "Release notes", a "Trash" link,
      "Merge & Center" in Excel. "Reply" and "Share" keep asking.
- [ ] **5. High.** A password on show, a PIN, a recovery phrase and an IBAN are sent to a hosted model. Hide the value by the field's name.
- [ ] **6. Medium.** Forwarding addresses on Google, DuckDuckGo, Bing and YouTube open without a yes, so a misled model could pass on screen text.
- [ ] **7. Medium.** The mouse can paste into a terminal unasked, by a right click or the "Paste" menu item.
- [ ] **8. Low.** Some commands that wipe a disk get a question, where the docs promise a refusal: `rm -rf ~/`, `dd of=/dev/sda`, `rmdir /s/q C:\`.

### B. Carrying out an action (after A)

- [ ] **9. High.** A yes still counts after the question's subject changed: "Delete 1 draft?" became "Delete all 4,212 messages", and OK was
      pressed. Run the whole safety check again after the yes.
- [ ] **10. High.** Enter sends a message in Slack and other chats in a browser unasked, when typing and Enter come in one reply. Several desktop
      chat apps are missing from the list too.
- [ ] **11. Medium.** A click by sight without a label can press Send unasked, when Windows reports the text inside the button.
- [ ] **12. High, also speed.** The second and later fields in one reply are mostly refused (9 of 15 in the log), so a form fills one field per
      model turn. The cause is likely, not proven: reproduce it first.

### C. Simple orders

- [ ] **13. High.** A lookalike name is pressed when the real one is not on screen: "subscribe" presses Unsubscribe, "chapter 12" presses Chapter 13.
- [ ] **14. High.** "Type hello and press enter" types all of those words. "Type cats in the search box" and "type my name" do the same, and
      "type how are you?" loses its question mark.
- [ ] **15. High.** "Stop typing", "stop scrolling", "that's enough" and "stop what you're doing" do not stop it.
- [ ] **16. Medium.** "Send it" counts as yes to any question, for example "OK to close Mail?".
- [ ] **17. Medium.** "Save" in a browser saves the web page, also when the page has a Save button. "Go back" ignores a Back button in the same way.
- [ ] **18. Medium, speed.** These need a model today and should not: "press enter twice", "scroll down twice", "scroll to the bottom of the page",
      "open the calculator", "undo twice".

### D. Running an order (after C and F)

- [ ] **19. High.** With three messages in one task, the model never sees the second one.
- [ ] **20. High.** Saying something during "do this, then that" drops the steps that are left, and it still reports "done".
- [ ] **21. High.** "Try again" tells the model that the order is finished and must not be repeated. "Again" after a simple order does nothing useful.
- [ ] **22. Medium.** The same app or page cannot be opened twice in one task.
- [ ] **23. Medium.** After "the app is not responding", the late action can still happen, and stop cannot reach it.
- [ ] **24. Low.** "Continue" can pick up an older order than the one just stopped.
- [ ] **25. High.** Switching windows: all 13 failures in the log were refused by our own checks, before Windows was asked. "Windows Terminal",
      "the Discord window" and "Discord (screen 2)" find nothing. One matcher for all routes, and list the open windows on a miss.
- [ ] **26. High.** The stop key and mute do not cancel words that were heard but have not run yet. The order runs anyway.

### E. Windows

- [ ] **27. High.** "Open Word" can report success when any window changes its title, or bring Discord forward. An app that is already in
      front fails after 8 seconds.
- [ ] **28. High.** Fixed drop-down lists, as in Windows Settings, cannot be set. Desktop.
- [ ] **29. Medium.** Search boxes with suggestions refuse any other text. With no suggestions they cost 0.6 s.
- [ ] **30. Medium.** A field that takes its text a moment later is reported as failed. Desktop.
- [ ] **31. Medium, also safety.** Apps that run their content in another process (Settings, Calculator, new Outlook) look unfocused, so the
      password and Enter checks see nothing. Desktop.
- [ ] **32. Medium.** A click by sight is cancelled when the page redraws the button under the pointer. Desktop.
- [ ] **33. Medium.** Switching to a hung app can block everything for 20 s. Desktop.
- [ ] **34. Medium.** With the terminal in front, an always-on-top window becomes the target instead of the last app used.
- [ ] **35. Medium, speed.** Scrolling a very long page may first search all of it, about 2 s each time. Desktop.
- [ ] **36. Low.** Switching windows looks once and gives up, although the window comes a moment later.

### F. Voice

- [ ] **37. High.** Choosing another microphone can leave it deaf: it says "Microphone: Webcam" and opens nothing, or closes the one that worked.
- [ ] **38. Medium.** When speech recognition fails, for example with a full graphics card, nothing is said. Say so, then fall back.
- [ ] **39. Medium.** Hold to talk: a microphone that will not open is silent, and opening it blocks the app.

### G. Models

- [ ] **40. High, also speed.** If Ollama starts after Groundjump, there are no pictures and no "do not think" setting for the whole session.
- [ ] **41. Medium.** One "overloaded" answer from OpenAI or Gemini ends the task. Try again up to twice before any text has come.
- [ ] **42. Medium, cost.** OpenAI and Gemini get no room for thinking, so a reply can be paid for and arrive empty.
- [ ] **43. Medium.** A wrong server address is reported as "ready", then as "I got stuck".
- [ ] **44. Medium.** With Claude Code from npm on Windows, stopping an order hangs and leaves the program running. This PC is not affected.
- [ ] **45. Low, cost.** Add Opus 5.6 and Sonnet 5.6, stop sending settings that the API refuses, and make Haiku 5.5 the default for `anthropic:`
      with no model named (today Opus 5.5, which costs far more).
- [ ] **46. Low.** Two misleading error texts: every 403 blames the key, and "failed with HTTP 200".

### H. Bubble, first start and settings

- [ ] **47. High.** A typo in any key setting stops the start, blames the stop key and names a file that is never read.
- [ ] **48. High.** A question can stay hidden for up to 6 seconds behind the message before it.
- [ ] **49. High.** When the bubble's process dies, the app carries on as if it were there. Start it again once, and say so.
- [ ] **50. Medium.** `--order` waits for ever when something is asked.
- [ ] **51. Medium.** `overlay = "false"` counts as on, and a settings file in the wrong encoding gives a traceback.
- [ ] **52. Medium.** With large text, a long question loses its end and the yes/no line, with no sign of it.
- [ ] **53. Medium.** Errors go after 6 seconds whatever their length. Use the reading time, as answers do.
- [ ] **54. Medium.** The command box loses a half-typed order when a task brings its window to the front. Desktop.
- [ ] **55. Medium.** Options before `demo` are ignored: `groundjump --listen off demo` opens the microphone.
- [ ] **56. Medium.** First start: `quit` becomes its name, and a wrong answer gets no second try.
- [ ] **57. Medium.** Choosing a model has dead ends (`custom:` without an address). `doctor` does not read the settings, and several settings are
      not in the guide.

### I. Mac, Linux and automatic tests

- [ ] **58. High.** GitHub's 15-minute failures: no test hangs. GitHub had no Mac free in 10 of 27 runs. Give macOS its own job and cancel runs
      that are out of date. macOS stays required.
- [ ] **59. Medium.** One run was lost to a slow package server. Add a time limit and one retry to that step.
- [ ] **60. Medium.** Test Python 3.11 and 3.13, build the package, and give each test a time limit.
- [ ] **61. Low.** The tests can be about 11 s faster with shorter waits, and no check lost.
- [ ] **62. High.** Linux: characters that are not on the keyboard can vanish while typing. Seen in one automatic run. Desktop.
- [ ] **63. High.** Linux: a failed start shows a traceback instead of what to install.
- [ ] **64. Medium.** Linux: Caps Lock turns typed letters round. Desktop.
- [ ] **65. Medium.** macOS: a missing Screen Recording permission is never noticed. Desktop.
- [ ] **66. Medium.** macOS: apps such as VS Code and Slack are never asked to show their buttons. Desktop.
- [ ] **67. Medium.** macOS: a click right after the approve key may become a right click. Desktop.
- [ ] **68. Medium.** macOS and Linux: a stop key that failed to start passes as working, and its own Esc can stop its task. Desktop.
- [ ] **69. Low.** macOS: "zoom in" and "open Finder" do not work, and a failed "open" counts as success.

### J. New (after D)

- [ ] **70.** "Tell me when the download is finished": wait on this computer, without a model. Today it costs a model call per look and then fails.
- [ ] **71.** Words for Groundjump itself: "microphone off", "help", "quit", "show that again", "what did you do". Also a sound when a question waits,
      off by default.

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
