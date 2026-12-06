# ReleaseRelay

ReleaseRelay watches public YouTube channels and announces new videos and Shorts to Discord and Telegram. It runs as one service with a browser dashboard and a SQLite database.

- Connect multiple YouTube channels and link each to one or more Discord webhooks or Telegram bots.
- Preview templates, test a destination connection and explicitly send a labelled test announcement.
- Inspect delivery history, filter it by channel, destination, platform or status, and export CSV. Overview displays monitoring status and supports **Check now** with the **R** shortcut.
- Keep a first-run baseline, prevent duplicate deliveries per destination, and persist retries across restarts.
- Simulate uploads, duplicate checks and independent delivery failures in an isolated demo workspace.

ReleaseRelay uses Python 3.12, FastAPI, SQLite, APScheduler, React and Vite. It reads public YouTube RSS feeds and requires no YouTube API key.

```mermaid
flowchart LR
    Browser[Dashboard over loopback or SSH tunnel]
    subgraph App[Single ReleaseRelay process]
        API[FastAPI dashboard and REST API]
        Scheduler[APScheduler]
        Poll[RSS poll and baseline]
        Dispatch[Delivery worker and retry queue]
        SQLite[(Production SQLite)]
        Demo[(Isolated demo SQLite)]
    end
    Browser --> API
    API -->|Check now| Poll
    Scheduler -->|Scheduled check| Poll
    Scheduler -->|Pending and due retries| Dispatch
    Poll -->|Read public Atom feed| YouTube[YouTube]
    Poll -->|Save uploads and queue deliveries| SQLite
    Dispatch <-->|Claim and record outcomes| SQLite
    Dispatch -->|Execute webhook with wait=true| Discord[Discord]
    Dispatch -->|Send text or photo| Telegram[Telegram Bot API]
    API <-->|Configuration and delivery history| SQLite
    API <-->|Simulated uploads and outcomes| Demo
```

## Run with Docker

Install Docker Engine with the Compose v2 plugin and Python 3. Clone or download this repository and open its root directory. Generate the environment file once, then build and start ReleaseRelay.

```bash
python3 scripts/generate-env.py
docker compose up --build
```

If you already have an installation, keep its `.env` and data volume. Use `sudo` for Docker commands if your host requires it. The first build downloads base images and dependencies.

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The following commands run the service in the background, show its status and logs, and stop or resume an existing container.

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f releaserelay
docker compose stop
docker compose start
```

The named `relay-data` volume keeps databases and migration backups across container replacements. `docker compose down` removes the container and network. Adding `-v` deletes the volume and its data. Run one backend worker against each data directory. The container runs as UID 10001 and publishes port 8000 only on host loopback.

## Install without Docker

Use Python 3.12 and Node.js 22.12 or later in the Node 22 release line. From the repository root, generate `.env` on first use and install the pinned dependencies.

```bash
python3.12 scripts/generate-env.py
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
```

For the bundled dashboard, build the frontend and start the backend from the repository root.

```bash
npm --prefix frontend run build
.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log --timeout-graceful-shutdown 45
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). For frontend development, leave the backend running and start `npm --prefix frontend run dev` in another terminal. Vite proxies `/api` from [http://127.0.0.1:5173](http://127.0.0.1:5173). FastAPI's [interactive API documentation](http://127.0.0.1:8000/docs) uses Swagger UI assets from a CDN.

## Environment

| Variable | Purpose |
| --- | --- |
| `RELEASERELAY_SECRET_KEY` | Required Fernet key. Generate once with `scripts/generate-env.py` or supply a valid key through the process environment. Keep a private backup. Losing it requires replacing saved Discord webhook URLs and Telegram bot tokens. |
| `RELEASERELAY_DATA_DIR` | Optional native data directory. Defaults to `data/` under the project root. Compose stores the databases under `/data/relay` inside the container. |
| `RELEASERELAY_FRONTEND_DIR` | Optional frontend build directory. Defaults to `frontend/dist/`. |

The native backend reads the root `.env` file. Explicit environment values take precedence. See [.env.example](.env.example) for the supported variables. Add destination credentials in the dashboard. Keep the databases and backups private, and store the key backup separately. Stop ReleaseRelay before taking a filesystem copy of its data, or use SQLite's online backup facility.

## Connect YouTube and Discord

1. On **YouTube Channels**, select **Add channel** and enter a public `UC…` channel ID, a `https://www.youtube.com/channel/UC…` URL, or a `https://www.youtube.com/@handle` URL. If automatic resolution fails, copy the channel ID from **YouTube Studio → Settings → Channel → Advanced settings**. Adding the channel validates its feed and saves the existing uploads as a baseline.
2. In Discord, open **Server Settings → Integrations → Webhooks → New Webhook**. Pick a text channel, save, and select **Copy Webhook URL**. Treat the URL as a password.
3. On **Destinations**, select **Add destination**, choose **Discord webhook**, paste the URL, and choose the associated YouTube channels. Set the template and colour using the live preview. Adding a destination or assigning it to a channel leaves existing uploads in history.
4. Use **Test connection** to verify the webhook with a read-only request. **Send test announcement** asks for confirmation before posting a clearly labelled message. Use **Check now** for a manual poll, or leave the backend running to poll automatically. The default is 120 seconds and the minimum is 30 seconds.

Templates support `{video_title}`, `{video_url}`, `{channel_name}`, `{published_at}` and `{description}`. Use doubled braces for literal braces. Discord previews may differ from Discord's Markdown renderer. Discord outgoing payloads disable mentions. Telegram escapes template and video text and adds a formatted release heading and YouTube button.

## Connect Telegram

1. Open the official **@BotFather** bot in Telegram, send `/newbot`, and choose a name and a username ending in `bot`. Copy the token it returns. Treat the token like a password and rotate it with BotFather if exposed. [Creating a Telegram bot](https://core.telegram.org/bots/tutorial#obtain-your-bot-token)
2. For a channel, create one from Telegram's **New Channel** menu, then use **Manage Channel → Administrators → Add Administrator** to add the bot. Grant **Post Messages**. For a group or supergroup, add the bot and allow it to send messages and, if desired, photos. For a direct conversation, the recipient opens the bot and taps **Start**. [Telegram channels](https://telegram.org/faq_channels)
3. For a public channel, use its `@username`. For a private channel, group, supergroup, or direct conversation, use the numeric chat ID. Channel and supergroup IDs commonly start with `-100`. See the steps below if you need to find the ID.
4. In **Destinations → Add destination**, choose **Telegram bot**. Enter the token and chat identifier, select the YouTube channels, and configure the template, thumbnail and silent notification options. One YouTube channel can have both Discord and Telegram destinations.
5. Select **Test connection**. It reads bot identity, chat metadata and applicable posting permissions, with no message sent. A successful check resolves a public username to the numeric chat ID for later deliveries. For direct conversations, a read-only check cannot guarantee the recipient will accept a message. **Send test announcement** explicitly sends a labelled message after confirmation.

### Find a numeric chat ID

For a new bot without another webhook or update consumer, add it to the target chat and generate an update. Publish a channel post after adding the bot as an administrator, send a command addressed to the bot in a group, or tap **Start** in a direct conversation. Then use the official Bot API from a trusted terminal. The following example keeps the token out of the command line and prints only the chat type and ID. [Telegram Bot API updates](https://core.telegram.org/bots/api#getting-updates)

```bash
read -rsp 'BotFather token: ' RELAY_BOT_TOKEN
printf '\n'
printf 'url = "https://api.telegram.org/bot%s/getUpdates"\n' "$RELAY_BOT_TOKEN" | curl -fsS --config - | python3 -c '
import json, sys
for update in json.load(sys.stdin).get("result", []):
    for key in ("message", "channel_post", "my_chat_member"):
        chat = update.get(key, {}).get("chat")
        if chat:
            print(chat["type"], chat["id"])
'
unset RELAY_BOT_TOKEN
```

Use a dedicated bot or obtain the ID from your existing update consumer if the bot already has a webhook. ReleaseRelay does not receive or poll Telegram updates.

### Telegram troubleshooting

| Result | Action |
| --- | --- |
| Invalid token | Replace it with the current BotFather token and test again. |
| Chat not found | Verify the numeric ID or public `@username`, add the bot to the chat, or have the direct recipient tap **Start**. |
| Permission denied | Grant channel posting permission, restore group membership or ask the direct recipient to unblock the bot. |
| Group migrated | Set the replacement chat ID shown in Activity and test the connection. |
| Rate limited | Allow the configured retry to run. Telegram's delay is honoured across destinations using the same bot. |
| No thumbnail | Enable **Include video thumbnail** and check photo permissions. ReleaseRelay uses text if no suitable thumbnail exists or Telegram explicitly rejects the photo. Uncertain sends require review in Telegram before retrying. |

## Upgrade an existing installation

Keep the existing `.env` and data volume, stop any other ReleaseRelay process, then rebuild as in the Docker quick start. Startup upgrades existing SQLite files to schema version 2. Before changing an existing database, it writes a private `*.before-v2-*.bak` SQLite backup beside it in the data directory. The additive migration marks existing destinations as Discord, preserves ciphertext and channel associations, and copies existing Discord message IDs into the new external message ID field. Once upgraded, later starts skip the migration. Keep the backups and encryption key private. An older app version requires the corresponding pre-upgrade database backup for rollback.

## Demonstrate without credentials

1. On **Settings**, enable **Demo mode** and save. ReleaseRelay opens a separate SQLite database with a sample channel and both platforms and pauses production checks and deliveries.
2. Select **Simulate upload** with **Successful delivery**. Inspect the embed preview and open **Activity** for the simulated records.
3. Return to **Settings** and choose **Repeat last upload**. The discovery and delivery counts remain zero.
4. Choose a simulated rate limit or failure and select which platform should receive it. Check **Activity** to see the other platform succeed independently.
5. Turn off **Demo mode** and save to return to production. A real destination demonstration uses the explicit test action from the production workspace.

## Delivery and troubleshooting

| Symptom | Action |
| --- | --- |
| No announcement immediately after setup | The initial feed forms the baseline. Publish a new video, wait for it to appear in RSS, and poll again. Verify the channel has an enabled destination. |
| YouTube handle lookup fails | Enter the `UC…` channel ID directly. YouTube can return a consent page or change its public HTML. |
| Webhook invalid or unavailable | Verify it with **Test connection**. Replace deleted or rotated credentials in the editor and manually retry affected deliveries. |
| Delivery is uncertain | Check the destination first. A server error, timeout, interruption or missing message ID can occur after a platform accepts a post. Manual retry requires acknowledging the duplicate risk. |
| ReleaseRelay is busy | Let the active poll or dispatch batch finish. Manual checks and webhook tests also have short rate limits. |
| Startup reports a missing key or lock | Generate a key for first use or restore your saved key. Verify that only one process uses the data directory. |
| Dashboard reports a missing build | Build the frontend before starting the backend, or open the Vite development URL. |

Disabling automatic checks pauses YouTube polling. Previously queued deliveries can still run. Pausing a channel stops checks and discovery for that channel. Disabling a destination holds its queue and skips new deliveries until re-enabled. Deleting a channel or destination removes its active configuration, stops pending deliveries and keeps the records available in Activity and CSV. Deleting a destination clears its encrypted credential. Adding the same channel or destination again reuses its record and preserves duplicate prevention.

Activity exports use the displayed workspace and current filters. If the active workspace changes in another browser tab, reload the dashboard before exporting.

Replacing the webhook ID or Telegram bot/chat pair moves old queued deliveries to failed for manual review.

Confirmed connection failures and HTTP 429 responses use persistent exponential backoff with up to five automatic retries. A platform’s requested delay takes precedence when longer. Invalid credentials and missing posting permissions stop automatic sends until an operator repairs the destination.

## Prepare for an Azure Linux VM

The same Compose setup can run on a Linux VM with Docker Engine and Compose v2. Use persistent disk storage for the Docker volume and retain the original Fernet key if moving an existing installation. Transfer configuration and database backups through a private channel, separately from the repository. Start a single ReleaseRelay instance after restoring its data.

Keep the Compose port binding at `127.0.0.1:8000:8000`. Allow inbound SSH from your administrative IP or private network through the VM's network security group. Leave dashboard port 8000 closed to inbound traffic. The VM needs DNS and outbound HTTPS for YouTube, Discord, Telegram and the registries used during builds. [Azure network security groups](https://learn.microsoft.com/en-us/azure/virtual-network/network-security-groups-overview)

Use key-based SSH and access the dashboard through a local tunnel from your computer.

```bash
ssh -N -L 8000:127.0.0.1:8000 azure-user@vm-host
```

Replace `azure-user@vm-host` with your SSH login, then open [http://127.0.0.1:8000](http://127.0.0.1:8000) on your computer. [Azure Linux SSH key setup](https://learn.microsoft.com/en-us/azure/virtual-machines/linux/create-ssh-keys-detailed)

## Security and limitations

- The dashboard trusts local operators and has no authentication. Keep the management port on loopback and limit access to trusted users. Avoid exposing it through a public reverse proxy.
- Saved Discord webhook URLs and Telegram bot tokens are encrypted, and the API exposes fixed masks. Outbound requests use allowlisted HTTPS endpoints with redirects disabled. The documented Uvicorn command and the container disable access logging. Keep request bodies out of intermediary logs. Treat Docker daemon access as privileged because it can inspect the container environment and read mounted data.
- Detection depends on public RSS entries, the poll interval and YouTube’s feed update timing. Extended downtime can miss uploads because the feed retains only recent history. The dashboard shows delivery telemetry.
- Use a standard Discord text channel. Discord forum and media thread routing and Telegram forum topic targeting are outside this release’s scope.
- One backend process and a local Linux filesystem are required. External sends can succeed even when their response is lost, so an uncertain delivery needs operator review.
- Dashboard timestamps display in the browser timezone. CSV timestamps use UTC.

## Verification commands

```bash
(cd backend && ../.venv/bin/python -m pytest)
npm --prefix frontend ci
node --test frontend/tests/*.test.js
npm --prefix frontend run build
docker compose config --quiet
docker compose build
```

Backend integration tests use local RSS fixtures and HTTPX mocks for YouTube, Discord and Telegram. Tests do not require live credentials.

