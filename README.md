# Community Cyber Safety Platform (CCSP): MVP

This is a community scam-reporting service for Zambia that works on **any phone**: basic and feature phones over USSD and SMS, with no data or smartphone needed. It is built by Skywave Technologies as a community service first. Banks, operators and the police can be connected later.

**Live demo:** https://mubanga1319-max.github.io/CCSP/ is a browser-only version of the phone simulator, built from `docs/`. No SMS is sent and no data leaves the browser.

## What it does

| For the public (any phone) | For the triage team (web console) |
| --- | --- |
| **Check a number** before paying (USSD option 1, or SMS the number) | Dashboard: open cases, call-backs, losses, scam numbers |
| **Report a scam** in 5 short screens, then get a 6-digit case number and next steps by SMS | Case list with filters, notes, and one-click status changes that SMS the victim |
| **Case status** by case number (USSD option 3, or SMS `STATUS 123456`) | Printable **evidence summary** the victim can take to their bank, mobile money provider or police |
| **Safety tips** by USSD and SMS | Scam-number register: confirm, dispute (appeal), clear, or leave on automatic |
| **Community agents** report on behalf of people with no phone or low literacy | Community agent register |
| Choice of language (English now; Bemba, Nyanja, Tonga, Lozi ready for translation) | Full log of every SMS in and out |

A **public website** at `/` offers the same service to smartphone users:

- check a number;
- report a scam, including a description and transaction ID;
- paste a scam message, which joins the campaign grouping;
- look up a case with the case number and the phone number used to report;
- read safety advice and the privacy notice.

It warns about confirmed scam campaigns, showing only a summary written by staff. Forms are protected by per-IP rate limits and a hidden honeypot field. The site needs no JavaScript and loads fast on slow connections.

A **phone simulator** at `/simulator/` lets you try every screen as a feature-phone user would, without a real short code. It's useful for demos and agent training.

## Quick start (development)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser          # your console login
python manage.py seed_demo                # optional demo data
python manage.py runserver
```

Then open:

- http://127.0.0.1:8000/ for the public website.
- http://127.0.0.1:8000/simulator/ for the phone simulator. Dial, pick English, and check `0965550001` (a confirmed scam in the demo data).
- http://127.0.0.1:8000/console/ for the triage dashboard. Log in with your superuser account.
- http://127.0.0.1:8000/admin/ for the full console.

Run the tests with `python manage.py test cases`.

## The USSD menu

```
[Choose language]          first visit only
Main menu
 1 Check a number   -> enter number            -> result + SMS
 2 Report a scam    -> what happened:
                         1 Mobile money scam  2 Fake call or SMS
                         3 Call from 'family' asking money (possible voice clone)
                         4 Hacked account     5 More ->
                              1 Threats or blackmail  2 Fake app or website
                              3 Fake video or AI      4 Other
                    -> [agents only: victim's phone]
                    -> scammer's number (0 = skip)
                    -> amount lost (0 = none)
                    -> when (today / this week / earlier)
                    -> consent to share (yes / no) -> case number + SMS with next steps
 3 Case status      -> 6-digit case number      -> status
 4 Safety tips      -> tips + SMS
 5 Language         -> choose
```

Design rules: no more than 5 options per screen, every screen under 182 characters, every SMS under 160 characters (one SMS), numeric-only case numbers (easy on a keypad), no free text. The tests check the screen and SMS lengths.

Threats and blackmail reports go straight to **Needs call-back**, so a trained person phones the victim.

## SMS keywords

| User sends | Reply |
| --- | --- |
| A phone number, or `CHECK 0971234567` | Scam check result |
| `STATUS 123456` | Status of their own case |
| A forwarded scam SMS (or `FWD` + the message) | Thanks, plus a warning if it matches a known scam |
| `HELP` or anything else | How to use the service |

## How a number becomes a "confirmed scam"

- 1 or more reports gives **Suspicious**. The user is told to be careful, not that the number is a scam.
- `CCSP_CONFIRM_THRESHOLD` (default 3) **different** reporters gives **Confirmed**. The same person reporting several times counts once. Reports marked *Rejected* don't count.
- Set `CCSP_AUTO_CONFIRM=0` to require a staff member to confirm every listing. This is recommended until you trust your data.
- Staff can **Confirm**, **Mark disputed** (when an owner appeals) or **Clear** a number. That locks its status, and **Return to automatic** unlocks it.

Note: when an agent files a report for someone **without** a phone, the agent's own number is the reporter. So several such reports from one agent count as one independent reporter. This is deliberately cautious.

## AI-era scams

AI changes scams in three ways that blocking numbers alone cannot keep up with. The platform responds to each:

| What AI changes | What the platform does |
| --- | --- |
| **Voice cloning**: a call that sounds like a child, parent or boss asking for money | Its own report type, with call-back and family code word advice by SMS. The dashboard tracks how often it happens. |
| **Scale**: thousands of slightly different messages from many SIM cards | People forward scam SMS to the service. Messages with the same wording are grouped into a **campaign**, so one staff decision covers every message and number in it. |
| **Fluent local-language messages, fake apps, sites and videos** | Report types for fake apps or websites and fake video or AI. Links in forwarded messages are recorded. The safety tips no longer rely on spotting bad English. |

**How campaign grouping works.** Each forwarded message is normalised: amounts, phone numbers, links and the greeting name are replaced with placeholders. It is then compared word-pair by word-pair with recent campaigns. At or above `CCSP_CAMPAIGN_MATCH` (default 0.45) similarity, it joins that campaign; otherwise it starts a new one marked *Unreviewed*. Any longer SMS with several words counts as a forwarded message, because most feature phones forward text as it is, without a keyword.

**In the console (Campaigns):**

- Rename a campaign so staff recognise it, e.g. "Fake MTN promotion prize".
- **Confirm as scam campaign**: every number found in its messages now returns a warning on a number check, and new matching forwards get "This matches a KNOWN SCAM".
- **Exclude** any genuine number a scam quotes (e.g. a real customer-care line) so it never gets a warning.
- **Merge** campaigns that turn out to be the same scam, or mark one **Not a scam**.
- **Flag as AI suspected**, based on staff judgement (high volume, many numbers, fluent wording).

The system does **not** try to detect AI-written text or deepfake audio automatically. Current detection tools are unreliable, and a wrong verdict would mislead people. Grouping by wording works whoever or whatever wrote the message.

A staff decision on an individual number (cleared or confirmed) always overrides the campaign rule.

## Connecting a real short code

The gateway code is isolated in `cases/gateways.py`. Point your USSD/SMS provider at:

| Endpoint | Purpose |
| --- | --- |
| `POST /gateway/ussd/` | USSD session callback |
| `POST /gateway/sms/` | Inbound SMS callback |

Protect both with `CCSP_GATEWAY_TOKEN`. The provider must send it as the header `X-CCSP-Token` or as `?token=` in the URL.

**USSD formats supported:**

- `cases.gateways.TextChainUssdAdapter` (default). Form fields `sessionId`, `phoneNumber`, `serviceCode`, `text`, with replies starting `CON` or `END`. Africa's Talking and many aggregators use this format.
- `cases.gateways.JsonUssdAdapter`. JSON `{session_id, msisdn, input, new}`, reply `{message, end}`.

If your aggregator uses another format, copy one of these classes (about 20 lines), adjust the field names, and set `CCSP_USSD_ADAPTER`.

**Outbound SMS backends** (`CCSP_SMS_BACKEND`):

- `ConsoleSmsBackend` (default). Nothing is sent; messages are logged and stored.
- `AfricasTalkingSmsBackend`. Set `CCSP_AT_USERNAME` and `CCSP_AT_API_KEY`; use `CCSP_AT_SANDBOX=1` for testing.
- `HttpJsonSmsBackend`. A template for any JSON API. Adjust `payload` to your provider.

Confirm Zambian network coverage, short-code costs and sender ID rules with whichever aggregator you choose.

## Translations

All public text is in `cases/texts.py`. Only English is filled in. Other languages fall back to English until translated.

```bash
python manage.py translation_status            # progress per language
python manage.py translation_status --export nya   # lines still to translate, ready to paste
```

Have each language translated **and checked by native speakers**, ideally people from the pilot communities. Safety messages must be exact. Keep `{placeholders}` unchanged and keep screens short. The length tests will fail if a translation is too long.

## Deploying

Step-by-step instructions for a Debian 12 server are in **[deploy/DEPLOY.md](deploy/DEPLOY.md)**: Nginx with HTTPS, a systemd service, PostgreSQL, a firewall, nightly backups, and a one-command update script. The staff console and simulator are limited to your LAN/VPN by Nginx.

## Production checklist

- [ ] Set every variable in `.env.example`. Settings come from environment variables, so with systemd use `EnvironmentFile=`.
- [ ] Use PostgreSQL, `CCSP_DEBUG=0`, a long random `CCSP_SECRET_KEY`, `CCSP_HASH_SALT` and `CCSP_GATEWAY_TOKEN`.
- [ ] Serve over HTTPS: `gunicorn config.wsgi` behind nginx, plus `python manage.py collectstatic`.
- [ ] Host in Zambia where possible, and run regular encrypted backups (the Synology NAS is a good target).
- [ ] Create console accounts per person, not shared logins. Give triage staff limited permissions rather than superuser.
- [ ] Decide on `CCSP_AUTO_CONFIRM` and the threshold before launch.
- [ ] Publish a privacy notice and the appeal process for wrongly listed numbers.
- [ ] Check obligations under the Data Protection Act 2021 and whether a licence is needed under the Cyber Security Act 2025.

## Project layout

```
config/            Django settings and URLs
cases/models.py    Cases, suspect numbers, agents, messages, USSD sessions
cases/ussd.py      USSD menu state machine
cases/sms.py       Inbound SMS keywords
cases/services.py  Shared logic: checks, reports, SMS sending
cases/gateways.py  Provider adapters (USSD in, SMS out)
cases/texts.py     All public wording, by language
cases/admin.py     Triage console
cases/web.py       Public website views
cases/forms.py     Public website forms
cases/ratelimit.py Per-IP limits for public forms
cases/templates/   Public website, dashboard, evidence summary, phone simulator
cases/static/      Website styles and self-hosted fonts (OFL)
deploy/            Debian 12 deployment: systemd, Nginx, deploy and backup scripts
cases/campaigns.py Scam campaign grouping (forwarded SMS)
cases/tests.py     48 automated tests
```

## Not built yet (next steps)

- Voice line (IVR) in local languages for users who cannot read. The services layer is ready for it.
- WhatsApp channel for uploading screenshots, voice notes and links.
- Scam alerts by SMS to a district when a campaign is confirmed. This needs a consent and opt-out design first.
- Phase 2 partner API, so banks and operators can query the scam register.
