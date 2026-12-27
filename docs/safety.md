# Safety and privacy

[Back to the README](../README.md)

## Safety

Every action passes a check just before it runs. The check is plain code. It does not ask a model, and it
uses what the operating system says is under the action, not what the model claims.

**It asks you first** before it sends, posts, pays, deletes, installs, accepts terms, signs out, or closes a window or an app (not a browser tab). It also asks
before typing into a terminal or another place that runs commands, opening a program, changing a security setting, filling in bank or identity details, acting in a password manager, pressing a button that has no name,
clicking by sight where it cannot read what is under the pointer, opening a web page you did not name,
and drawing with the mouse in an app that is not known as a drawing app.

It goes by the name of a button. "Confirm order", "Add extension" and "Enable content" ask, and so do "Leave" and "No" in a window that says that
something is not saved. A link asks when it begins like a command, however long it is. A row in a list asks like a button, unless its name is clearly that of a thing: an email
with its sender and time, a file name such as "payment 2026.pdf", a channel, or "Release notes". With any doubt it asks, so a song called "Drop it" gets a question.
A few buttons only sound risky and do not ask: "Merge & Center", "Merge layers", "Reset filters", "Turn off microphone", "Turn off Night light" and leaving full screen or reading mode.

**It always refuses** to read or fill password fields, answer Windows security prompts, or type commands that
would wipe a disk.

### How much it asks

You choose one of three modes, with `permissions` in the settings or `--permissions` for one run. Groundjump shows the mode when it starts.

| Mode | What it does |
|---|---|
| `ask` | Asks before every risky step, also for each edit in a document. One yes to clicks by sight covers that window until the order is done |
| `edits` | The default. One yes covers the ordinary edits in a document, see below |
| `auto` | Edits in a document run without a question, and so do clicks on something without a name or that it cannot read |

**No mode switches the check off.** In all three, it still asks before it sends, shares, publishes, pays, deletes files, installs, closes
without saving, types into a terminal, acts in a password manager or a security app, opens a web address you did not name, or uses an MCP
tool that you did not trust or that has changed. What it refuses, it refuses in every mode.

In `auto`, a click it cannot read still needs a yes where it could easily be one of those things: in chat, mail, password and security
apps, terminals, code editors, file managers, system settings and installers, in a small window that talks about paying or deleting, and
in a browser on mail, chat and payment pages, on your own network, or when it cannot read the address.

**"Don't ask me again"**, as the answer to a question, is a yes. It also stops more questions of that kind in that program, or on that website,
until you quit. "Stop asking me", "you don't need to ask again" and "yes to all" do the same, also just after your yes. For the steps
that always need a question it counts as one yes, and Groundjump says that it will ask again next time. That goes for deleting anything outside
a document too.

**A yes has to be the whole answer.** "Yes and open Notepad" is a new order, and the step it asked about is not done. The name
you gave it may be in there: "yes, Bob" and "yes and then Bob" are a yes.

**"Do it end to end, I'll approve it at the end"** in your order is a yes to the ordinary edits in documents, for that order only. Then
Groundjump asks once, when it is finished. Everything that no mode leaves out still asks on the way, so it will stop before it sends or shares.
Only your own words count, never text on the screen or from the model, and "ask me first" takes it back. It does nothing in the mode `ask`, and nothing for a page in a browser
whose address cannot be read. Such an order can edit any document it opens, so say which one you mean, or ask for a new one.

**Only you choose the mode.** It is read once, at the start. There is no order, no action for the model and no tool that changes it, and
text on the screen cannot either. Any step that may write to the settings of Groundjump is a question in every mode. It goes by the name
of the file, so it also asks about a `config.toml` of another program.

Also:

- **Before you have finished speaking,** only one step can run: opening an app, switching to a window or scrolling. It passes the same check,
  and a step that would need a question does not run early. Nothing is sent, deleted, typed, pressed or paid before the sentence has ended,
  in any mode. Names such as "reset" or "uninstall" wait as well.
- **Slides, texts and tables:** in the mode `edits`, in programs for making documents, such as PowerPoint, Word, Excel, LibreOffice, Figma, the Craft apps and drawing apps, and on
  the pages of Google Slides, Docs and Sheets, Canva and Office on the web, it asks once whether it may edit. Your yes covers typing,
  Enter, deleting on the page and clicks it cannot read. It holds until you quit: in a browser for that one document, elsewhere for
  that program. It still asks every time before it sends, shares, pays, installs, deletes a file or closes something.
- **Commands:** the address bar of Explorer, the Run box and the Start menu run commands too, so what goes there needs a yes, and one
  covers writing it and the Enter after it. The name of an app in the Start menu needs none. In code editors such as VS Code it asks
  before typing into the terminal, and wherever the editor does not say which part has the keyboard. Pasting with the mouse asks too: a right
  click in a terminal, or "Paste" in its menu.
- **Files:** opening a program, script, installer or shortcut from a file manager needs a yes, and so does opening a download in a browser.
  Explorer hides file endings, and only its Details view says what a file is. In the other views it asks about every file
  or folder that you did not name yourself.
- **Security settings:** switches such as real-time protection, the firewall or remote desktop need a yes, on or off. So does
  choosing something else in a list with such a name, a slider among them, and one that acts as a button, such as "slide to pay". That holds for the mouse and the arrow keys too.
- **Searching the web** opens Google, YouTube or Wikipedia without a question, with the words you said in the address. A simple search order never
  takes words from the screen.
- **Keys** count by what they do, not by how a model spells them: `shift+del` is `shift+delete`.
- **The keys for volume and music** need no yes anywhere, also in a terminal: the system takes them, not the app in front.
- **Enter in a chat** needs a yes, in chat apps and on pages such as Slack, Teams, Discord, WhatsApp or Messenger, also when no Send button is on screen.
  Elsewhere it asks when Enter could press a button that needs one. In a search field it does not ask.
- Otherwise a yes only counts for what you were asked. After your yes, Groundjump reads the window and does the whole check again. If the question
  would now be another one, because the text, the address or the switch has changed, nothing happens and the model looks again.
- When the model does several steps in one go, a step whose risk depends on the rest of the window is checked against the window as it is by then,
  for example with a dialog that an earlier step opened.
- If another window comes to the front while it types, typing stops. A click by position is refused when another app covers that place.
- On Windows it waits for a short moment without input from you before it types or moves the mouse, so that your input and its own do not mix.
- A web address can carry text from your screen to a stranger. So a page opens without a question only when you named the site, or
  when it is one of a short list of well-known ones. On those that search, that holds for a search, not for an address that leads on to another site. Addresses on your own network, such as a router, always need a yes, unless you said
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
- Only the usual commands that wipe a disk are recognised and refused. Any other gets a question, like every command.
- A button with a harmless name that does something harmful will get through.
- A chat box on a page that is not known as a chat is only noticed by its Send button, or by a field that says "Type a message".
- In `auto`, so will a button without a name, in an app or on a website that is not on the lists above. If it sends or pays, nothing asks you.
- An MCP tool you trust runs without a question. If it can write files, it could also change the settings of Groundjump. It is only asked
  about when the folder `.groundjump` is in what it is given.
- Hostile text on a web page may still mislead a model into harmless-looking steps.
- A misled model could also draw something misleading over a window. Clicks go through drawings to the app below, so say
  `clear the drawing` before you click on something that is covered.
- With the open microphone, anyone near it can give orders by saying the name, and a "yes" from somebody else in the 10 seconds
  after a question counts as yours. Use push to talk when that matters.
- A password that an app or page shows as ordinary text, outside a field, reaches the model like any other text.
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
- **Password fields** are never read into that text. A field called password, PIN or recovery phrase is `[hidden]` for every model, also while the page
  shows what is in it. Fields for bank and identity details, such as an IBAN or a passport number, are `[hidden]` for a model that is not on this
  computer. This goes by the name of the field, mostly in English, so the same words outside a field are not hidden. A picture shows whatever the
  window shows.
- **Claude models:** for Opus, Sonnet and Fable, Groundjump turns on Anthropic's server-side fallback. If one model
  wrongly refuses a request, Anthropic may answer it with another Claude model. Haiku does not use this.
- **Log:** `~/.groundjump/latency.jsonl` holds timings, the name of the model, the kinds of steps (such as `click` or `paint`, and whether they worked), why a
  step did not work, as a fixed word such as `gone` or `no_such_window`, and the place in the program where an error came from. It never holds what you said, wrote or had on your screen. Turn it off with `log_latency = false`.
  If the overlay fails to draw something, `overlay-problems.txt` beside it gets the kind of error and the place, nothing else.
- There is no telemetry.
