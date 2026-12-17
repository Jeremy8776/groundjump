# Safety and privacy

[Back to the README](../README.md)

## Safety

Every action passes a check just before it runs. The check is plain code. It does not ask a model, and it
uses what the operating system says is under the action, not what the model claims.

**It asks you first** before it sends, posts, pays, deletes, installs, accepts terms, signs out, or closes a window or an app (not a browser tab). It also asks
before typing into a terminal or another place that runs commands, opening a program, changing a security setting, filling in bank or identity details, acting in a password manager, pressing a button that has no name,
clicking by sight where it cannot read what is under the pointer, opening a web page you did not name,
and drawing with the mouse in an app that is not known as a drawing app.

**It always refuses** to read or fill password fields, answer Windows security prompts, or type commands that
would wipe a disk.

Also:

- **Slides, texts and tables:** in programs for making documents, such as PowerPoint, Word, Excel, LibreOffice, Figma, the Craft apps and drawing apps, and on
  the pages of Google Slides, Docs and Sheets, Canva and Office on the web, it asks once whether it may edit. Your yes covers typing,
  Enter, deleting on the page and clicks it cannot read. It holds until you quit: in a browser for that one document, elsewhere for
  that program. It still asks every time before it sends, shares, pays, installs, deletes a file or closes something.
- **Commands:** the address bar of Explorer, the Run box and the Start menu run commands too, so what goes there needs a yes, and one
  covers writing it and the Enter after it. The name of an app in the Start menu needs none. In code editors such as VS Code it asks
  before typing into the terminal, and wherever the editor does not say which part has the keyboard.
- **Files:** opening a program, script, installer or shortcut from a file manager needs a yes, and so does opening a download in a browser.
  Explorer hides file endings, and only its Details view says what a file is. In the other views it asks about every file
  or folder that you did not name yourself.
- **Security settings:** switches such as real-time protection, the firewall or remote desktop need a yes, on or off.
- Otherwise a yes only counts for the button you were shown. If the button changes, Groundjump does not press it.
- If another window comes to the front while it types, typing stops. A click by position is refused when another app covers that place.
- On Windows it waits for a short moment without input from you before it types or moves the mouse, so that your input and its own do not mix.
- A web address can carry text from your screen to a stranger. So a page opens without a question only when you named the site, or
  when it is one of a short list of well-known ones. Addresses on your own network, such as a router, always need a yes, unless you said
  the whole address. The same goes for an address typed into the address bar of a browser.
- Before a command from an MCP server runs, the question lists every argument. Long ones are shortened in the bubble, which then says
  so, and the terminal shows all of it.
- An MCP tool that describes itself differently than before asks again, even when you trusted it, and shows its new description.
- Settings are only read from your own `.groundjump` folder, or from a file you name with `--config`. A `groundjump.toml` in the folder
  you start from is not used, because it could have come with a download and can start programs.
- Text on the screen is marked as data for the model. A web page cannot say "yes" for you.

**Limits you should know:**

- The check on web addresses covers opening a page and the address bar. It does not cover text that a misled model writes into a form on
  a page, or links it clicks there.
- Code typed into the developer tools of a browser is not recognised as a command.
- A security setting is recognised by its name. In the Windows Security app, every switch counts. Commands in the Run box and in Explorer
  are recognised in common European languages only.
- Changes to an MCP tool are noticed at the next start, not while Groundjump runs. The first description is taken as it is.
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
- **Screen text** goes to the model you chose, and Groundjump says at the start whether that is on this computer. With a local model it
  stays there. Models in Ollama's cloud and servers elsewhere on your network do not count as local. With a hosted one, the names and values of the elements in the window go to that company, and sometimes a picture of the window.
- **Finding a place to draw:** Groundjump takes a picture of the screen, also of other windows on it, and of your other screens
  when there is no room. It only looks for empty parts. The picture stays in memory, goes to no model and is dropped at once.
- **Keys, card numbers and one-time codes** in that text reach a model that is not on this computer as `[hidden]`, when they look like one. This is a net with
  holes: a secret in an unusual form goes through, and pictures still show everything.
- **API keys** go only to the company they belong to, and never unencrypted. The key for a `custom` server needs an https address, unless
  the server runs on your computer.
- **MCP tools:** what each one said about itself is kept in `~/.groundjump/mcp-tools.json`.
- **Clicking by sight:** how a model writes down a place is kept in `~/.groundjump/pointing.json`, with its name. Nothing from your screen is in it.
- **Password fields** are never read into that text. A picture shows whatever the window shows.
- **Claude models:** for Opus, Sonnet and Fable, Groundjump turns on Anthropic's server-side fallback. If one model
  wrongly refuses a request, Anthropic may answer it with another Claude model. Haiku does not use this.
- **Log:** `~/.groundjump/latency.jsonl` holds timings, the kinds of steps (such as `click` or `paint`, and whether they worked) and the
  place in the program where an error came from. It never holds what you said, wrote or had on your screen. Turn it off with `log_latency = false`.
  If the overlay fails to draw something, `overlay-problems.txt` beside it gets the kind of error and the place, nothing else.
- There is no telemetry.
