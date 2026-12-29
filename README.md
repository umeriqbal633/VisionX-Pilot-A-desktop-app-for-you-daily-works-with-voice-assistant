# VisionX

A desktop assistant for Windows by VisionX Intelligence. You type (and later speak)
commands in English, Urdu or Roman Urdu, and VisionX opens apps, websites and more.

**Status:** the app with a window and tray icon. Say "Hey VisionX", hold Ctrl+Alt+Space, or type. It opens apps
and websites, sends WhatsApp messages, controls the PC, reminds you, answers questions, and finds and reads files.

## Start

Double-click `VisionX.pyw` in this folder, or run:

```powershell
.\.venv\Scripts\python.exe -m assistant.main
```

- **Say "Hey VisionX"** and your command in one go, or wait for the beep and then speak.
- **Interrupt it** by speaking while it talks. "Ruko" or "bas" just makes it quiet.
- **Closing the window** keeps VisionX running next to the clock; right-click its icon to quit.
- **The window:** your PC, open apps and coming reminders on the left (click an app or a routine to use it), the
  conversation on the right. Make it narrow and only the logo and the conversation stay.
- **Listening on/off** (F4) closes the microphone. **Stop** (Esc) ends what VisionX is saying. F11 = full screen.
- **Closing the window only hides VisionX**; it keeps listening. **Quit VisionX** at the bottom ends it. After an update,
  just start it again: the old copy ends by itself and the new one takes over.
- **Drop a file** on the window, or click there to choose one, and ask about it. VisionX only reads it.
- **Phone:** switch it on in the Phone page and scan the code with your phone's camera. On the same Wi-Fi you can then
  type or dictate commands, answer yes or no, and read the replies. "Disconnect all phones" makes a new code.
- **Setup, Sound, Look, Memory** below the logo: your Gemini key, the voice, languages, microphone, loudspeaker,
  start with Windows, colours, and what VisionX remembers about you.
- **Languages:** speak Urdu, Punjabi, English or about 70 others, and change whenever you like; VisionX answers in
  the language you just used. Say what you usually speak under `live` in `assistant/config/settings.yaml`, where you
  can also pick another voice.
- **Go on talking:** for 6 seconds after an answer you don't need "Hey VisionX" (`follow_seconds`, 0 = off).
- "Hey VisionX" is recognised on this PC. Your voice goes online (to Google Gemini) only for the command after it,
  speech in those 6 seconds, your answer to a question, what you say over a reply, or while you hold the hotkey.
  On Gemini's free plan Google may use it to improve its products.
- **Free limit:** live conversation has a daily limit that starts again at midnight Pacific time. When it is used up,
  VisionX goes on with the same voice, about a second slower, and with the Windows voice if that runs out too.

## Setup (once)

Requires Windows and Python 3.11+ (developed on 3.14).

```powershell
cd "C:\path\to\Hey VisionX"
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
notepad .env
```

In `.env` (in the project folder, next to `.env.example`, never in `.env.example` itself),
add your keys and save:

- `GEMINI_API_KEY=` (free, https://aistudio.google.com/apikey): understands and hears you, and
  reads files, videos, the screen and the camera picture. VisionX works with only this key,
  except for spoken web answers.
- `GROQ_API_KEY=` (free, https://console.groq.com): web answers, and the backup when Gemini is
  slow, busy or over its free limit.
- `VISIONX_ANTHROPIC_KEY=` (https://console.anthropic.com): to use Claude Haiku instead,
  add this key and change that line to `provider: anthropic`.

> Never rename it to `ANTHROPIC_API_KEY`. Claude Code reads that name and would bill the
> API key instead of your Claude Pro plan.

For WhatsApp, install WhatsApp Desktop from the Microsoft Store, log in, then create your
contacts file (it is git-ignored; only the example is committed):

```powershell
copy assistant\config\contacts.example.yaml assistant\config\contacts.yaml
notepad assistant\config\contacts.yaml
```

Replace the two fake entries with real ones. Numbers can be written as `0300 1234567`,
`03001234567` or `+92 300 1234567`.

For voice mode, Windows also needs the Microsoft Visual C++ Redistributable (free):
`winget install Microsoft.VCRedist.2015+.x64`.

## Run

```powershell
cd "C:\path\to\Hey VisionX"
.\.venv\Scripts\python.exe -m assistant.main          # the app (window + "Hey VisionX")
.\.venv\Scripts\python.exe -m assistant.main --voice  # voice in the terminal, only with the hotkey
.\.venv\Scripts\python.exe -m assistant.main --text   # typed mode
```

**With the hotkey:** hold **Ctrl+Alt+Space**, speak, release. You hear a beep when recording
starts and stops. VisionX prints what it heard, does it, and speaks a short reply. When it
asks something ("Which Ali?"), just answer; you don't need to repeat the command. For a
WhatsApp read-back, say **yes** or **ji**. Say `exit` or press Ctrl+C to quit.

**Typed mode:** type a command and press Enter. Type `exit` (or `bye`, `band karo`) to quit.

While testing, each command shows a timing line (recording, speech-to-text, brain, skill).
Turn it off with `show_timings: false` in `settings.yaml`.

To check how speech-to-text writes your voice (Latin vs Urdu script), record a few clips and
compare settings: `.\.venv\Scripts\python.exe -m assistant.tools.stt_script_test --local`.

Example commands:

| You type | VisionX does |
|---|---|
| `chrome kholo` | Opens Chrome |
| `open calculator` | Opens Calculator |
| `youtube chalao` | Opens youtube.com |
| `lahore ka mausam search karo` | Google search |
| `time kya hua hai` | Tells the time |
| `Ali ko message bhejo ke main late hoon` | Reads it back, and on "haan" sends it in WhatsApp |
| `Sara ki chat kholo` | Opens your WhatsApp chat with Sara |
| `Umer wale Chrome mein YouTube kholo` | Opens YouTube in that Chrome profile (matched by name or email) |

**WhatsApp:** names don't have to be in `contacts.yaml`; VisionX searches WhatsApp itself and asks if several fit.

| You say | VisionX does |
|---|---|
| `WhatsApp pe Bilal99 search karo` | Finds and opens that chat |
| `Mere number pe message bhejo: doodh lana` | Sends it to yourself: the contact whose name contains "(Me)" |
| `Bilal99 ko message bhejo kya haal hai` | Reads it back; after your yes it is sent |
| `Bilal99 ko voice message bhejo` | After your yes and the beep, speak. It is sent when you are quiet for 2 seconds; **Stop** or Esc throws it away |

**Video, programs, typing and games:**

| You say | VisionX does |
|---|---|
| `Atif Aslam ka gaana chalao` | Plays it from YouTube inside the window (`browser mein chalao` = in the browser) |
| `video rok do` / `aage karo` / `awaz kam karo` / `full screen` | Controls it |
| `meri trip wali video chalao` | Plays your own file |
| `ek calculator ki website bana do` | Writes it into Documents, VisionX Projects, and opens it (about a minute, in the background) |
| `us mein dark mode add karo` / `undo` | Changes the last project, or takes that back |
| `yahan likho ke meeting kal 5 baje hai` | Types where your cursor is; Enter and buttons only after your yes |
| `meri games batao` / `GTA chalao` | Steam and Epic games |
| `woh kaam kahan tak pohncha` / `woh kaam rok do` | Background work |

At the first start of each day VisionX tells you about your day. It can also ask about your tasks after a quiet hour (Setup page, off
at first). When you copy a longer text, a small panel offers to translate, explain, sum up or correct it (Look page to switch off).

**PC control:**

| You say | VisionX does |
|---|---|
| `awaz 40 kar do` / `Spotify ki awaz kam karo` | Sets the PC's or one app's volume |
| `screen ki roshni barhao` / `dark mode on karo` | Brightness, dark mode |
| `gaana roko` / `next song` | Play/pause, skip |
| `Chrome ko left pe karo` / `sab minimize karo` | Arranges windows |
| `excel kholo` | Opens any program in the Start menu |
| `Chrome band karo` / `close everything except VS Code` | Closes apps (asks first; "Save?" questions still appear) |
| `battery kitni hai` / `PC slow kyun hai` | Battery, processor, memory, disk space |
| `PC band karo` / `restart karo` / `screen lock karo` | Power (asks first, except lock) |
| `wifi band karo` / `bluetooth on karo` | Wi-Fi and Bluetooth (asks first) |
| `wapas pehle jaisa karo` | Undoes the last volume, brightness, dark mode or window change |

**Everyday help:**

| You say | VisionX does |
|---|---|
| `10 minute baad chai yaad dilana` / `har Friday 1 baje namaz yaad dilao` | Reminds you with a notification and speech, even when VisionX is closed |
| `mere reminders batao` / `9 baje wala delete karo` | Lists or deletes reminders |
| `mera sheher Lahore hai yaad rakho` / `mera sheher bhool jao` | Remembers or forgets facts about you (it also notices them by itself) |
| `hum kya kar rahe the?` / `kal kya baat hui thi?` | Goes on from your earlier conversations, also after a restart |
| `mujhe assignment karna hai, likh lo` / `mere kaam batao` / `assignment ho gaya` | Keeps your to-do list |
| `hamari baatein bhool jao` | Deletes the saved conversations (asks first) |
| `aaj ka din kaisa hai` / `briefing do` | Date, weather, today's plans, low battery and the news |
| `aaj ki khabren sunao` / `cricket ki news batao` | Reads out today's headlines as a news site prints them |
| `electric bikes par research karke report banao` | Reads several pages and saves a Word report with its sources in Documents |
| `jo copy kiya hai uska tarjuma karo` / `fix the grammar of this` | Changes the text you copied; paste the result with Ctrl+V |
| `jo copy kiya hai woh samjhao` | Explains or sums up the text you copied |
| `dollar ka rate kya hai` | Searches the web and tells you the answer |
| `kal mausam kaisa hoga` | Weather for your city or any other, up to 9 days ahead |
| `Atif Aslam ka gaana chalao` | Plays the top YouTube result |
| `is video ka summary do` | Sums up the YouTube video that is playing, one you name, or one whose link you copied |
| `Lahore se Dubai ki flight dekho 5 January ko` | Opens Google Flights with the route filled in |

**The web page in front** (Chrome, Edge, Firefox and others):

| You say | VisionX does |
|---|---|
| `page neeche karo` / `sab se upar jao` / `page bara karo` | Scrolls, zooms |
| `naya tab kholo` / `ye tab band karo` / `peeche jao` | Tabs, back, forward, reload |
| `is page ka khulasa batao` / `is page pe price kya hai` | Reads the page and answers |
| `contact us pe click karo` | Follows that link; a button is read back first and waits for your yes |

News, briefings, reports and web answers share Groq's free daily limit: roughly 15 news requests or reports a day.

VisionX never types into a web page. What a page says goes to Gemini only when you ask about it.

**Routines:** one name for up to 8 commands.

| You say | VisionX does |
|---|---|
| `good morning routine banao: Lahore ka mausam batao, chrome kholo, volume 40 karo` | Reads the steps back and saves them |
| `good morning` | Runs it at once |
| `good morning mein aaj ki khabar bhi add karo` / `volume wala step hata do` | Changes it |
| `har roz subah 7 baje good morning routine chalao` | Runs it every day, even when VisionX is closed |
| `mere routines batao` / `good morning routine delete karo` | Lists or deletes routines |

A routine with a risky step (closing apps, sending a message, shutting down) asks once before it starts;
a scheduled one was already approved when you scheduled it.

**Alerts:** VisionX tells you by itself, with a notification and speech.

| You say | VisionX tells you when |
|---|---|
| `dollar 290 se upar jaye to batana` / `sona 3 lakh tola se neeche aaye to batana` | The rate passes your number |
| `battery 30 percent ho to batana` | The battery is that low (or full, if you ask for that) |
| `Lahore mein barish hone wali ho to batana` | Rain is coming |
| `internet band ho jaye to batao` | The internet goes, and when it is back |
| `cricket ki khabrein rozana batao` | Once a day, news on that topic (up to 5 topics) |
| `mere alerts batao` / `dollar wala alert hata do` | Lists or removes alerts |

Low battery (20%) and a nearly full disk (10 GB left) are on from the start. Alerts only work while VisionX
is running (its tray icon is enough). Between 11 PM and 7 AM they are shown but not spoken; change
`quiet_hours` under `alerts` in `assistant/config/settings.yaml`. Rates are daily reference rates from
[Frankfurter](https://frankfurter.dev), so they differ a little from your bank's or jeweller's price.

**Files, screen and camera** (only in Desktop, Documents, Downloads and Pictures; change the list
under `files` in `assistant/config/settings.yaml`):

| You say | VisionX does |
|---|---|
| `kal wali PDF dhoondo` / `isko kholo` | Finds a file, then opens it |
| `notes ko Documents mein move karo` / `is ka naam bills rakh do` | Moves, copies, renames, makes folders |
| `purani invoice delete karo` | Moves it to the Recycle Bin (asks first) |
| `downloads folder organize karo` | Sorts loose files into folders by type (asks first) |
| `invoice mein total kitna hai` / `is PDF ka summary do` | Reads PDF, Word, Excel, PowerPoint, text and pictures |
| `beach wali photo wallpaper lagao` | Changes the wallpaper |
| `screen pe kya error hai` | Looks at the main screen and answers |
| `camera se dekho mere haath mein kya hai` | Takes one camera picture and answers |

Say `wapas pehle jaisa karo` to undo a move, copy, rename, tidy or wallpaper change. VisionX never
overwrites a file, never starts programs or scripts from your folders, and never touches hidden files.

> **Privacy:** a file, screen or camera picture you ask about is sent to Google Gemini. On Gemini's
> free plan Google may use it to improve its products, so don't ask about anything confidential.

What VisionX remembers is on this PC, in `assistant/config/`: facts (`memory.yaml`), your to-do list (`tasks.yaml`), what was
said (`conversation.jsonl`) and short notes about it (`notes.yaml`). The parts it needs are sent to the online brain (Gemini, or
Groq as the backup) with your commands. It refuses passwords, PINs, card and ID numbers. The **Memory** page shows and deletes
them. The technical log `assistant/logs/actions.jsonl` also holds your commands; delete that file yourself if you want it gone.

If a name is close but not exact ("Zaid Atak"), VisionX asks "Did you mean Zaid Attock?";
just answer yes or no. If it matches nobody, or more than one contact (two "Ali"s), it asks
instead of guessing.

**WhatsApp groups:** groups have no phone number, so list them in `groups.yaml` (git-ignored):

```powershell
copy assistant\config\groups.example.yaml assistant\config\groups.yaml
notepad assistant\config\groups.yaml
```

Write each group's `name` exactly as WhatsApp shows it (spaces, brackets, emojis), plus
`aliases` you'd say. Then: `C10 group mein bhejo ke class 8 baje hai`. VisionX reads it back,
and after your yes it searches WhatsApp for the group, opens it, checks the open chat is exactly
that group, types the message (line breaks kept, `@all` becomes WhatsApp's "mention all
members") and presses Send. It brings WhatsApp to the front and clicks into the message box, so
don't use the mouse or keyboard for those few seconds. If the group already has unsent text,
or the chat that opens isn't exactly that group, nothing is sent. Group messages can be
scheduled like any other command (`har roz 7:50 pe C10 group mein link bhejo`).

**Scheduled tasks:** add a time or repetition to any command and VisionX schedules it:

| You say | VisionX does |
|---|---|
| `har roz subah 9 baje Saad ko good morning bhejo` | Every day at 9:00 AM sends that WhatsApp |
| `every weekday at 8:30 YouTube kholo` | Mon–Fri at 8:30 AM opens YouTube |
| `kal shaam 5 baje Saad ko message karo ke main aa raha hoon` | Once, tomorrow at 5:00 PM |
| `har Monday aur Thursday raat 9 baje calculator kholo` | Weekly on those days |
| `mere scheduled tasks batao` | Lists them, numbered |
| `9 baje wala task delete karo` / `task 2 delete karo` | Deletes one (asks yes/no first) |

VisionX reads the whole schedule back once; your yes approves every future run (scheduled
WhatsApp messages are sent without asking again). Tasks run through Windows Task Scheduler
(folder "VisionX"), even when VisionX isn't open; if the PC was off or asleep, the task runs
as soon as it's back on. You need to be logged in; a WhatsApp send that can't be verified
(e.g. locked screen) is left typed and logged as not sent.

**WhatsApp auto-send:** after your yes, VisionX checks that WhatsApp's message box holds exactly
your message, clicks Send, and says "Sent" only once the box is empty; otherwise it leaves the
message typed and tells you. Turn it off
with `auto_send: false` under `whatsapp:` in `settings.yaml`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

All external calls (the LLM, launching apps, opening the browser) are mocked, so tests are
free and need no API key.

## Configuration

All in `assistant/config/`:

| File | What it holds |
|---|---|
| `choices.yaml` | What you picked in the window; it goes over `settings.yaml` (git-ignored) |
| `settings.yaml` | Assistant name, LLM provider/model, hotkey, speech-to-text, voice |
| `apps.yaml` | Apps VisionX may open: name, aliases, `.exe` path or URI |
| `websites.yaml` | Sites opened directly; everything else becomes a Google search |
| `contacts.yaml` | Your contacts: name, aliases, phone (git-ignored; see `contacts.example.yaml`) |
| `groups.yaml` | Your WhatsApp groups: exact name, aliases (git-ignored; see `groups.example.yaml`) |
| `corrections.yaml` | Words speech-to-text keeps getting wrong → what you meant (git-ignored; see `corrections.example.yaml`) |

**Teaching VisionX your voice:** when it mishears the same word again and again (check the
`You (voice): ...` line), add it to `corrections.yaml`, e.g. `gronkolo: chrome kholo`.

VisionX opens the apps in `apps.yaml` and any program in your Start menu; websites only from
`websites.yaml`. For a nickname or an app that isn't found, add an entry to `apps.yaml` (find Store apps' URIs or paths with `Get-StartApps` in PowerShell).

Every action is logged to `assistant/logs/actions.jsonl` (not committed). The log includes
WhatsApp message text and contact names, so it stays on this PC.

## Adding a skill

Create one file in `assistant/skills/` with a `Skill` subclass (`name`, `description`,
`parameters` JSON schema, `risk` = `"safe"` or `"confirm"`, and `run(**params) -> Result`;
optionally `check(**params)` to ask a question before the read-back, and `confirm_prompt`),
plus a test in `assistant/tests/`. It's picked up automatically; no core changes.

## Cost

Right now everything is free: the brain and speech-to-text run on Gemini's free tier, with
Groq as a backup and Windows voices when Gemini's are used up. Switching
the brain to Claude Haiku (`provider: anthropic`) costs roughly $1/month for personal use.

## Data credits

- Weather: [MET Norway](https://api.met.no), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- City list: [GeoNames](https://www.geonames.org), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), reduced.
