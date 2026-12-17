# Speed

[Back to the README](../README.md)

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

**From the last word to the first action.** A computer voice was fed to the listener at the speed of speech, with Whisper on the card and
no language model, on 17/12/2026. These are first figures from only 2 runs before and 3 after the change that starts the first step
early. A longer comparison has not been finished. A negative time means that the action came while the sentence was still going on.

| Sentence | Before | Now |
|---|---|---|
| "press new game" | 873 ms | 395 ms (318 to 881) |
| "scroll down and then press new game" | 928 ms | -553 ms |
| "scroll down and then press top left and then press centre" | 935 ms | -1841 ms |
| "scroll down and then set subject to lunch on Friday" | 1022 ms | -1790 ms |

Only the first step of a longer sentence starts early, and only a harmless one. The steps after it still wait for the end of the sentence.

**Pauses in speech** come on top. After a complete simple order it waits 300 ms, less for "stop", and otherwise 450 ms, plus 400 ms for longer
requests. On the card, recognition happens inside that pause. The risk: if you hesitate for 300 to 450 ms in "press Save ... as", "press Save"
runs. Going on after a pause costs one more recognition.
