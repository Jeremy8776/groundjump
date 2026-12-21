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
  two rounds, so your own figure can be anything from none to all. `uv run groundjump bench --rounds 10` plays ten. Another 10 rounds with `gemma4:26b`, an hour earlier, were all
  finished without a wrong press, and two later ones were finished with 70 wrong presses. `gemma4:latest` and `llama3.1:8b` finished no round when last
  measured, before the latest changes.
- The window shows its Next button only during the second test, and hides Start next during the third. With that button
  visible, models also pressed it and so left the game.
- It is one small window on one computer. Large apps and web pages take longer to read. No hosted model was measured.

**From the last word to the first action.** Measured on 17/12/2026 with the same script before and after the change that starts the first step
early: a computer voice was fed to the listener at the speed of speech, with Whisper on the card and `gemma4:26b` loaded. Two rounds of 6 runs
each, with both medians shown. A negative time means that the action came while the sentence was still going on.

| Sentence | Before | Now |
|---|---|---|
| "press new game" | 871 and 875 ms | 349 and 373 ms |
| "scroll down and then press new game" | 843 and 844 ms | -692 and -654 ms |
| "scroll down and then press top left and then press centre" | 876 and 874 ms | -1938 and -1930 ms |
| "scroll down and then set subject to lunch on Friday" | 860 and 859 ms | -1871 and -1887 ms |
| "scroll down and then write a short note about lunch in the message body" | 844 and 845 ms | -2745 and -2733 ms |

Here the first action is the scroll, which the script only notes and does not carry out, so the time that scrolling itself takes is missing. "Press new
game" does not start early. It is quicker because the window is now read while you speak. One run in twelve still took 874 ms.

Only the first step of a longer sentence starts early, and only a harmless one. The steps after it still wait for the end of the sentence.

**Pauses in speech** come on top. After a complete simple order it waits 300 ms, less for "stop", and otherwise 450 ms, plus 400 ms for longer
requests. On the card, recognition happens inside that pause. The risk: if you hesitate for 300 to 450 ms in "press Save ... as", "press Save"
runs. Going on after a pause costs one more recognition.
