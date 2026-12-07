# Personal call agent

Describe a phone call in plain English. An AI plans it, asks you for anything it's missing,
writes a full call plan (goals, tone ladder, red lines), and shows it to you. Once you approve,
an AI voice agent makes the call and reports back.

## Start it

**Mac:** double-click **Start Call Agent.command**. **Windows:** double-click
**Start Call Agent.bat**. A Terminal (Mac) or Command Prompt (Windows) window opens, then the page
opens in your browser at http://127.0.0.1:8765. Leave that window open while you use the page;
closing it stops the app. To start it from Terminal instead, see
[Running it from Terminal](#running-it-from-terminal).

The first launch sets things up, which takes a few seconds. It needs Python 3.10 or newer. On Windows,
get it from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH** on
the installer's first screen; the launcher tells you if Python is missing.

The page only works through the link the app opens when it starts (it carries a one-time key that
changes on every launch), so other programs on your computer can't use it. If you close that tab,
copy the link from the launcher's window. A bookmark to the plain address won't work after a restart.

The first time, macOS may say the file is from an unidentified developer. Right-click it,
choose **Open**, then **Open** again. If it says it isn't executable, run
`chmod +x "Start Call Agent.command"` in Terminal once from this folder. On Windows, if a blue
"Windows protected your PC" box appears, click **More info**, then **Run anyway**.

The page runs only on your computer. Nothing is reachable from other computers.

## Using the page

It works like a chat: the conversation is above and a prompt box is at the bottom.

1. **Describe the call** (there's an example you can click). Say who to call, what happened,
   what you want, and how hard to push.
2. **Answer its questions.** The planner looks up public facts itself (the company's number,
   rules like a town ordinance) and asks only for what it can't find. Answer in one message, in
   any order. Skip anything you don't know.
3. **Review the call plan.** You see the number and where it came from, anything it wants you to
   double-check, and the full plan. Then you can:
   - **Call**: dials the number shown.
   - **Test call…**: asks for a number (yours, or a friend's who agreed to play the other side)
     and calls that instead, using the same plan. It remembers the last number you used.
   - **Edit brief**: edit the plan by hand.
   - **Change number**: use a different number for the real call.
   - **Type changes** in the prompt box ("make it less pushy", "don't ask for a credit") and it
     rewrites the plan.

   **Nothing is dialed until you press Call or Test call.**
4. **Watch it run.** Status updates appear as it queues, rings, connects and ends. The call runs
   in the cloud, so you can close the tab. Results are also in the Vapi dashboard under Call Logs.
5. **Read the report:** summary, what was agreed, reference numbers, money, how far it escalated,
   a recording link and the transcript. Test calls are marked **TEST**.

Plans are saved in `briefs/` and reports in `call_reports/`. **New call** starts over.

**Handoff (bringing you into the call):** add your phone under **Settings → Your phone, for
handoffs**. The planner then asks, for each call, whether you'll be able to answer. If the rep
insists on the account holder, needs something the agent can't share (like your SSN), or offers
something only you can accept:

1. The agent asks the rep to hold, then your phone rings. The incoming number may be your agent's
   Twilio number or the company's, so don't rely on "Silence Unknown Callers" for these.
2. Answer and say hello. A short screening assistant then tells you who's on the line and what
   they need, and asks you to say "connect me". It connects only after a clear yes from a live person. If it hears voicemail,
   a beep, or "not now", it cancels.
3. If you don't answer or decline, the call goes back to the agent. It tells the rep you're
   unavailable, gets a reference number and a direct callback number, and wraps up.
4. Once you're connected, the agent leaves the call. The report covers everything up to the
   handoff.

The plan card shows whether handoff is on, and **Turn handoff on/off** switches it per call.
Testing tip: if you test-call your own phone, a handoff would ring that same (busy) phone, so have
a friend play the rep to test handoff itself. Handoffs use Vapi's warm-transfer feature, which Vapi
labels experimental, so try it with a friend before relying on it.

**Expressive voices (Cartesia):** the voice list also has 8 Cartesia voices (Leo, Jace, Kyle,
Gavin, Maya, Tessa, Dana, Marian), the ones Cartesia recommends for emotion. They run through Vapi's
built-in Cartesia integration, so you don't need a Cartesia account; Vapi bills them like the
other voices (check a call report's cost to compare). With **Change tone of voice as it escalates** on, the agent stays calm and
direct at the cooperative and firm levels, and at the assertive level starts each frustrated reply
with an "angry" tone mark (one per reply, which is what Cartesia handles best) while also wording
it to sound fed up, since Cartesia reads emotion from the words too. To test it, use **Hear it** on
a Cartesia voice: answer and say hello, it speaks calmly, then say "push back" and its next reply
should sound angry. If you hear the words "emotion" or "angry" read out, turn the toggle off.
If it just sounds flat, Vapi isn't passing the marks through; the frustrated wording still helps.

**Start of calls:** on real and test calls the agent stays quiet until the other side speaks
(a person's hello, or a phone menu), so it never talks over the greeting. Previews and handoff
calls to you work the same way: say hello when you answer.

**Reference numbers and complaints:** the agent asks for a reference number on every call where
it reaches a person, even if nothing gets resolved, and reads each one back. If the top of the tone
ladder doesn't work, it asks the company to log a formal complaint and gets the complaint number
and expected response time. If they won't, it asks how to file one. The planner also looks up the
relevant regulator (e.g. a state utility commission or the FCC) and puts how to file with it in
the plan, so you have next steps. The report lists every number and whether a complaint was filed.

**Voice:** choose the agent's voice in **Settings → Voice on calls** (Vapi's 22 built-in voices,
with short descriptions). **Hear it** rings your phone (your handoff phone, or it asks for a number);
answer, say hello, and the voice introduces itself, so you hear exactly how it sounds on a call. It costs a few cents
and hangs up on its own. Your choice is saved in `settings.json`. Voices that have Vapi's newer
"Version 2" use it automatically, which costs a bit less.

**History:** the sidebar (toggle it with **History**) lists every session, newest first, with its
status: Planned, Test call, Called, or In progress. Click one to view it read-only: the full
conversation, plan and report. **Back to current** returns to the session you're working on.
Sessions are saved in `sessions/` as they happen, so they survive restarting the app.
To delete one, hover over it in the list and click **✕** (or use **Delete** while viewing it).
After you confirm, its conversation, call plan and call report (with the transcript) are
permanently removed from this folder. A session can't be deleted while its call is in progress. Plans and
reports from before history was added appear too, showing just the saved plan and report.

The planner refuses calls meant to harass or deceive, calls where the planned recipient is a
private individual, and calls to emergency services. Test calls to you or friends are fine: the
plan is for the real business, and only the dialed number changes.

## One-time setup (about 20 minutes)

1. **OpenAI API key** (for planning): platform.openai.com → API keys. This is separate from a
   ChatGPT subscription.
2. **Vapi account** (for calling): vapi.ai → create a **private** API key.
3. **Twilio number**: Vapi's free numbers can't call out. Sign up at twilio.com, **upgrade the
   account** (trial accounts only call verified numbers and play a trial message first), and buy
   a US local number (about $1-2/month).
4. **Connect them**: in Vapi, go to Phone Numbers → Import → Twilio. Enter your Account SID, Auth
   Token and the number, then copy the **phone number ID** Vapi shows.
5. **Start the app.** The first time, it asks for your OpenAI key, Vapi private key and Vapi
   phone number ID. It checks each one with OpenAI and Vapi, shows which number your calls will
   come from, and saves them. To change them later, use **Settings**. Leaving a field blank
   keeps what's saved, and the page only ever shows the last 4 characters.

### Where your keys are stored

Keys go in your operating system's encrypted credential store, through the
[keyring](https://pypi.org/project/keyring/) library: Mac Keychain, Windows Credential Manager,
or Linux Secret Service. Look for entries named `spades-call-agent`. The code is the same on
every OS. Where no credential store exists (e.g. a bare server), or keyring isn't installed,
keys go in a `.env` file in this folder that only your account can read. Whenever a credential
store is available, any keys found in `.env` are moved into it and removed from the file.
Environment variables, if set, take priority over both.

## Running it from Terminal

The launchers keep a private Python environment in `.venv/` with the one library the app uses,
keyring (`requirements.txt`); everything else is Python's standard library. The launcher creates
`.venv/` the first time it runs. If you haven't used a launcher yet, set it up once from this
folder instead. On a Mac:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

On Windows (Command Prompt):

```bat
py -3 -m venv .venv && .venv\Scripts\pip install -r requirements.txt
```

Then start the page with `.venv/bin/python webui.py` (Windows: `.venv\Scripts\python webui.py`).
Add `--no-browser` if you'd rather open the link it prints yourself.

## Command-line version

Everything also works without the page. After the one-time setup in
[Running it from Terminal](#running-it-from-terminal), the first run asks for your keys in
Terminal. On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`:

```bash
.venv/bin/python callagent.py "Call Waste Management about my missed yard waste..."
.venv/bin/python callagent.py --test-to +1YOURNUMBER "..."           # test call
.venv/bin/python callagent.py --plan-only "..."                       # write the plan, don't call
.venv/bin/python callagent.py --brief briefs/x.md --to +18005551234   # reuse a plan
```

## Customizing

Prompt files are read on every plan and call, so edits take effect without restarting the app.

| What | Where |
|---|---|
| How the planner thinks, what it asks, what it refuses, the plan format | `prompts/planner.md` |
| Example plan the planner imitates | `examples/wm_yard_waste.md` |
| Rules for every call (honesty, phone menus, hold, recap) | `prompts/call_rules.md` |
| Handoff rules, and what to do when handoff is off | `prompts/handoff_rules.md`, `prompts/no_handoff_rules.md` |
| Tone-of-voice rules for expressive voices | `prompts/emotion_rules.md` |
| The assistant that rings you during a handoff | `prompts/handoff_screener.md`, `prompts/handoff_summary.md` |
| The summary written after each call | `prompts/call_summary.md` |
| What the report extracts | `prompts/outcome_schema.json` |
| Models, max call length, default voice | `spades/config.py` (planner `gpt-6.2-astra`, voice `gpt-4o`, max 45 min) |
| The voice list | `spades/voices.py` |

## How the code is organized

`callagent.py` (Terminal) and `webui.py` (the page) are small launchers for the `spades` package.
Dependencies point one way, from the entry points down to the infrastructure:

| Layer | Modules |
|---|---|
| Entry points | `spades/cli.py`; `spades/webui/` (`server.py` HTTP and security, `session.py` the working session, `history.py`, `settings_api.py`, `commands.py`, `messages.py`) |
| Wiring | `spades/app.py` builds every service once; both entry points start there |
| Services | `spades/planner.py` (planning turns), `spades/calling/` (Vapi assistant payloads, placing and following calls), `spades/verification.py` (checking keys) |
| Domain | `spades/brief.py`, `spades/reports.py`, `spades/voices.py`, `spades/prompts.py` |
| Infrastructure | `spades/credentials.py` (keyring and `.env`), `spades/preferences.py` (`settings.json`), `spades/storage.py` (private, crash-safe files), `spades/integrations/` (OpenAI and Vapi clients) |

The page itself is `web/index.html`, `web/styles.css` and `web/app.js`. Library code raises
exceptions from `spades/errors.py` rather than exiting; each entry point decides how to show them.

Run the tests from this folder. They need only Python 3.10 or newer, with no setup, keys or
network (OpenAI, Vapi and the keyring are faked):

```bash
python3 -m unittest        # Mac
py -3 -m unittest          # Windows
```

## Cost

Planning is a few cents. Calls run roughly $0.10-0.30 per minute all in, so a 20-minute call with
hold time costs a few dollars.

## Notes

- Calls are recorded. New York is a one-party-consent state. Tell friends you test with that
  they're being recorded.
- The agent always says it's an AI calling on your behalf. Some reps won't deal with a third
  party; plans tell it to get a reference number anyway.
- Hanging up mid-call isn't in the page yet. Use the Vapi dashboard if you need to stop a call.
