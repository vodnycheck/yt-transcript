# YouTube Transcript Archive

A personal YouTube transcript and comment archive for Ubuntu, with a web interface and an optional Telegram bot. It runs in Docker and stores its data in SQLite on the host.

- Save videos by URL, browse saved transcripts, copy plain text, and export TXT or comment JSON.
- Select captions automatically using the original audio language; use local Whisper when captions are definitively missing or explicitly requested.
- Store comment threads with parent IDs and browse them with pagination.
- Receive two transcript files in Telegram, then request a summary immediately or later using a stable short video ID.
- Generate summaries with local Ollama models or OpenRouter, with background status and a separate processing receipt.

The web interface supports English (default) and Russian. Telegram menus currently use Russian with some English status messages. Summary prompts currently produce Russian summaries; changing the web language does not change transcript or summary language.

## Quick start

Install Docker Engine and the Docker Compose plugin, then run:

```bash
git clone git@github.com:vodnycheck/yt-transcript.git
cd yt-transcript
# Create configuration only if it does not already exist.
test -f .env || cp .env.example .env
chmod 600 .env
mkdir -p data
docker compose up -d --build
```

Open [http://localhost:18080](http://localhost:18080). For another device on the same network, use the laptop's address and port `18080`; `hostname -I` lists its local addresses. Change `WEB_PORT` in `.env` if the port is occupied.

The Compose configuration publishes the web port on the host interfaces. The web archive has no user login and is intended for a trusted local network. For access only from the laptop, change the port mapping to `127.0.0.1:${WEB_PORT:-18080}:8080` in [docker-compose.yml](docker-compose.yml).

YouTube caption/comment retrieval needs no API key. Whisper needs no API key, but downloads model weights on first use. Ollama runs separately on the host. Telegram and OpenRouter require their own credentials and are optional.

## Configuration

Copy [`.env.example`](.env.example) once, then edit `.env`. Never overwrite an existing `.env` with the example: it may contain your credentials. Compose passes the supported settings to the application. After changing them, run:

```bash
docker compose up -d --build
```

### Archive and transcription

| Setting | Default | Purpose |
| --- | --- | --- |
| `WEB_PORT` | `18080` | Host web port; the container listens on `8080`. |
| `TRANSCRIPT_LANGS` | `auto` | Original-language selection, or comma-separated preferences such as `ru,en`. |
| `MAX_COMMENTS` | `300` | Initial comment scan limit; `all` requests all available comments. |
| `WHISPER_ENABLED` | `true` | Automatic local fallback for definitively missing/empty captions. |
| `WHISPER_MODEL` | `medium` | Multilingual faster-whisper model. |
| `WHISPER_CPU_THREADS` | `4` | CPU threads for Whisper, using int8 computation. |
| `AUDIO_CACHE_TTL_HOURS` | `48` | Audio cache reuse window. |
| `AUDIO_CACHE_MAX_MB` | `2048` | Audio cache quota, with oldest-file eviction on writes. |
| `SECRET_KEY` | Empty | Optional stable Flask signing key; an empty value generates one per process start. |

`DISPLAY_TIMEZONE` is currently set directly in Compose to `Europe/Warsaw`; edit that entry to change web display times. The database stores UTC timestamps. `DATA_DIR=/data` is also set in Compose and is bound to the host's `./data` directory.

For optional account cookies, put a Netscape-format file at `data/cookies.txt` and uncomment `COOKIES_FILE: /data/cookies.txt` in Compose. A `.env` entry alone does not enable this commented setting. Keep cookies out of source control and logs.

### Telegram

| Setting | Default | Purpose |
| --- | --- | --- |
| `TELEGRAM_BOT_ENABLED` | `false` | Start the bot in the application process. |
| `TELEGRAM_BOT_TOKEN` | Empty | Token issued by [BotFather](https://core.telegram.org/bots/tutorial#obtain-your-bot-token). |
| `TELEGRAM_ALLOWED_USER_IDS` | Empty | Comma-separated numeric Telegram user IDs, not usernames. |

Enable the bot only after setting the token and allowlist. It accepts private messages and callbacks from allowed users. Long polling needs no public webhook or additional port.

`AI_AUTO_SUMMARY` remains in the configuration for compatibility; it does **not** enable automatic Telegram summaries. Plain video links automatically request local-only summaries when the saved transcript fits `SUMMARY_LOCAL_MAX_BYTES`. Flags, commands, or buttons can explicitly request other summary modes. This policy does not depend on `AI_AUTO_SUMMARY`.

### Summary and question models

| Setting | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_URL` | `http://172.17.0.1:11434` | Host Ollama address reachable from the container; adjust for your machine. |
| `OLLAMA_SUMMARY_MODEL` | `qwen3:8b` | Local summary model. |
| `SUMMARY_BACKEND` | `auto` | Default mode: `auto`, `local`, or `cloud`. |
| `SUMMARY_LOCAL_MAX_BYTES` | `20000` | Maximum timestamped transcript size in UTF-8 bytes for local processing in auto mode. |
| `OPENROUTER_API_KEY` | Empty | Key from [OpenRouter settings](https://openrouter.ai/settings/keys). |
| `OPENROUTER_MODEL` | `google/gemini-3.8-flash` | Question-answering model. |
| `OPENROUTER_SUMMARY_MODEL` | `google/gemini-3.8-flash` | Primary cloud summary model. |
| `OPENROUTER_SUMMARY_FALLBACK_MODEL` | `anthropic/claude-sonnet-5.5` | Internal cloud fallback model. |
| `OPENROUTER_SUMMARY_MAX_COST_USD` | `2.00` | Conservative reservation across all cloud attempts for one summary job. |
| `OPENROUTER_SUMMARY_MAX_INPUT_PRICE` | `2.00` | Provider input-price ceiling, USD per million tokens. |
| `OPENROUTER_SUMMARY_MAX_OUTPUT_PRICE` | `10.00` | Provider output-price ceiling, USD per million tokens. |

These are configured model IDs and price ceilings, not a quotation of current provider prices. The summary budget and fallback policy apply to summaries; `/ask` and `/askall` use their separate client.

Install/pull the local model on the host:

```bash
ollama pull qwen3:8b
```

Ollama and its models are outside the application container. Ensure its listening address is reachable from Docker; `localhost` inside the application container refers to that container, not the host. Keep unauthenticated Ollama within a trusted network.

## Web workflow

1. Submit a YouTube URL, Shorts URL, or video ID on the home page.
2. Follow the background stages for metadata, comments, captions or Whisper, and saving.
3. Open the saved video to read or download its transcript and browse comments.

Caption selection uses explicit language preferences first, then the original audio language reported in metadata. Within the selected language, human-created captions take priority over automatic captions. If no preferred track matches, another available track may be used. The saved language and transcript method show what was actually selected.

**Copy text** copies the entire saved transcript without timestamps, regardless of the visible text filter. It uses the Clipboard API with a browser fallback, or selects text for manual copying when clipboard access is unavailable. Reading, copying, exporting, and opening saved videos do not contact YouTube.

Active pages poll the local `/v/<id>/status` endpoint every three seconds. They reload once when processing finishes. A failed status poll stops polling until a manual page refresh; it does not start another download. Comment update timestamps show the last successful save, including time and time zone.

### Comment threads and large archives

Comments are indexed SQLite rows with a comment ID and parent ID. Existing records are updated by ID, and absent records are retained rather than treated as deleted.

- **Refresh comments** rescans the previously requested depth, updating saved records and adding new ones. After an all-comments scan, refresh also requests all available comments.
- **Download 300 more** increases the scan depth and adds at most 300 new records. The extractor rereads the beginning with a larger limit; there is no persisted continuation cursor. YouTube ordering can change, so the exact next batch is not guaranteed.
- **Download all** runs in the background. After a successful complete scan, further “more”/“all” requests are blocked until a refresh is needed.

These actions do not fetch the transcript again. The page renders 20 top-level threads with three reply previews each; an individual thread paginates replies in groups of 100. This bounds browser rendering without loading the complete archive. JSON export still contains the saved comments.

## Telegram workflow

Send `/start` or `/menu` to open the persistent menu. **My videos** lists saved entries in pages of eight with stable short IDs, video cards, and summary buttons. The current button labels are Russian. A transcript response includes its ID and a command such as `/summary 12`.

| Command | Action |
| --- | --- |
| `/menu`, `/start` | Show the button menu. |
| `/help` | Show a single help message with commands, flag aliases, examples, ID rules and cloud billing notes. Also accepts `help` or `помощь`. |
| `/videos [PAGE]` | Browse the complete saved list; `/videos 2` opens page two. |
| `/use ID` | Select a saved video for later questions and commands. |
| `/transcript [ID]` | Send both saved transcript TXT files, with and without timestamps. |
| `/status [ID]` | Read saved download/summary status; defaults to the selected video. |
| `/summary [ID] [-local\|-cloud]` | Request a summary or retrieve an existing result. |
| `/ask QUESTION` | Ask about the selected video's saved transcript. |
| `/askall QUESTION` | Search saved transcripts across the archive and answer with source links. |

Short flags are available without collisions: `-c` / `-cloud` (OpenRouter), `-l` / `-local` (local only), `-s` / `-summary` (configured summary routing), and `-w` / `-whisper` (force Whisper). They are separate whitespace-delimited tokens. For example: `VIDEO_URL -c`, `/summary 12 -c`, or `VIDEO_URL -w -c`. Short and long forms of the same mode may be combined; conflicting local/cloud modes are rejected.

Video commands accept a short numeric ID such as `12` or `#12`, a YouTube ID, or a URL. Short IDs are resolved within the sender's list. Entries are sorted by archive creation time, newest first, with a video-ID tie-breaker. Short IDs identify persistent bookmarks, not chronological positions: importing older archive entries later can give them larger IDs. Existing IDs are never renumbered when sorting changes. Commands with an optional ID use the selected video when it is omitted. Ordinary text is treated as a question about the selected video. Unknown slash commands show help instead of being sent to a model.

Examples:

```text
https://www.youtube.com/watch?v=VIDEO_ID
https://www.youtube.com/watch?v=VIDEO_ID -s
https://www.youtube.com/watch?v=VIDEO_ID -cloud
https://www.youtube.com/watch?v=VIDEO_ID -w -cloud
/summary 12
/summary 12 -cloud
/summary 12 -local
/status 12
```

A plain link saves/selects the video and delivers the two transcript files. If the timestamped transcript fits `SUMMARY_LOCAL_MAX_BYTES`, the bot then queues a local-only summary, regardless of `SUMMARY_BACKEND`. A local failure is reported without cloud fallback. Larger or missing transcripts do not trigger inference; request `/summary ID` later. Existing saved videos are reused. `-s` / `-summary` explicitly requests a summary using the configured routing policy, including cloud for long sources: both transcript files are sent before inference is queued, then the summary arrives later. Add `-cloud` to a link to force an OpenRouter summary immediately, regardless of transcript size. `-c` is its short form; it starts with the configured lower-cost primary model and uses the internal fallback only for eligible failures. A mode flag (`-local` or `-cloud`) on a video link also requests a summary. Cloud generation is paid and sends the saved transcript to OpenRouter. Use only one mode flag.

`/summary 12` can be used after the original upload or after a restart. It works from the saved transcript without downloading it again or resending the transcript files. A video card offers one OpenRouter summary button, transcript delivery, and status. Users do not choose individual cloud models. Summary actions in the list, video card, and below transcript files reflect saved state: waiting/running jobs offer status, completed jobs offer cached result delivery, and only absent/failed jobs offer an OpenRouter request. The transcript keyboard is sent after automatic summary queueing. Old request buttons recheck state before starting work. Ready results are offered only when their source/configuration identity matches the current transcript. Duplicate requests preserve the active job and its delivery; a bare `/summary ID` reuses a current completed result, while explicit `-c` or `-l` can select another mode once no job is active. Requests for new cloud generation select OpenRouter; local mode remains available with `/summary ID -local`. Cloud actions are explicitly labeled and the surrounding text notes that they are paid.

With one allowed Telegram user, the list also includes existing web uploads. With several users, each list contains that user's remembered links/selections. This is a shared archive, not a multi-tenant access boundary: permitted users can select other saved videos by YouTube ID, and `/askall` searches the archive.

### Summary delivery and processing receipt

The bot sends the summary text with explicit clickable YouTube timestamps in every message part, a `VIDEO_ID-summary.txt` file, and a **separate processing-information message** containing:

- Short video ID, actual model, and service (Ollama or OpenRouter).
- Processing time excluding queue wait.
- Token usage reported by the service and API-reported cloud cost.
- Cache use, routing/fallback reason, and creation time in UTC.

Missing billing data is shown as unknown or partial. A cached redelivery reports no new inference charge and labels the original processing statistics. Local inference has no OpenRouter charge. Model identity and billing come from application/API metadata, not generated summary text.

### Status and delivery recovery

Download watches, selections, library IDs, and the processed-update cursor persist in SQLite. Telegram status checks read local state after long polls, roughly every ten seconds. `/status` includes summary backend/model, route, stage, part counts, and the last update.

The polling connection recovers from network errors with delays of 2–60 seconds; rate-limit delays are respected. Invalid credentials and conflicting pollers are checked at most once every five minutes. This reconnects the receiver; it does not replay outgoing files or already claimed actions.

Updates and deliveries are claimed before side effects. A crash or failed send can therefore lose a reply. Request `/transcript` or `/summary` again to retrieve saved output. Interrupted inference jobs are marked as errors and require a manual request. Docker restarts do not keep a sleeping laptop awake.

## Summary routing and limitations

| Mode | Behavior |
| --- | --- |
| `auto` | Timestamped source up to 20,000 UTF-8 bytes goes to Ollama; larger source goes to the primary OpenRouter model. A local processing error can fall back to cloud if a key exists. |
| `local` / `-l`, `-local` | Use Ollama only, including for long transcripts. |
| `cloud` / `-c`, `-cloud` | Use the primary cloud model, with at most one eligible fallback to the second model. |

The default is controlled by `SUMMARY_BACKEND`; explicit command flags override it. The threshold is based on source bytes, not video duration. A missing cloud key produces an error when the selected route needs OpenRouter.

### Cloud processing

Cloud summaries send the full saved timestamped transcript, title, and video ID to OpenRouter. Local failure fallback uses that original source, not failed local notes. Comments and Telegram identity are not included.

Cloud summaries always start with the configured primary model (currently Gemini); Sonnet is an internal fallback. There are at most two explicit cloud requests per summary job, with provider fallback disabled in each request. Network errors/timeouts, HTTP 408/429/5xx, structured refusals, and invalid/empty/incomplete responses may trigger the second model. HTTP 400/401/402/403 and configuration errors stop processing. Ordinary prose refusals and factual mistakes are not reliably detected.

Each inference request has a 300-second read timeout. The cloud client uses a conservative UTF-8 byte upper bound with framing allowance and an 8,192-token output allowance against a 1,000,000-token context ceiling. Oversized input fails explicitly rather than being truncated. Changing models requires checking that these assumptions remain suitable.

Before each call, the client reserves input/output cost using the configured price ceilings. The default $2 reservation covers the entire job, including a possible second attempt; it is not the expected bill. A failed or timed-out attempt stays reserved because it may have been billed. Successful responses are cached by source, prompt recipe, and model. API usage is used for reported cost; the reservation is never presented as the actual charge.

### Local processing

Ollama processes the complete timestamped transcript in parts bounded to 20,000 UTF-8 bytes, then combines partial summaries hierarchically. There is no fixed 32-part cutoff. Progress counts completed parts rather than estimating completion time. Output truncation and context overflow produce errors.

The default local model is `qwen3:8b`. Context defaults conservatively to 32,768 tokens. For the supported official Qwen variants, an optional verified tokenizer enables smaller 8,192/16,384-token contexts when the framed prompt and output fit. Put the [pinned tokenizer JSON](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/resolve/cdbee75f17c01a7cc42f958dc650907174af0554/tokenizer.json) at `data/tokenizers/qwen3-instruct-2507-tokenizer.json`. Its required SHA-256 is:

```text
aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4
```

Missing or invalid tokenizer files retain the conservative context path. Output caps are 1,400 tokens per partial and 3,200 for the final summary. The Qwen3 8B request disables thinking.

One summary worker handles at most five queued/running jobs, separately from downloads and question answering. Identical active/completed jobs are reused, conflicting active jobs for a video are rejected, and failures have a 60-second manual-retry cooldown. Cached partials can be reused on a manual retry.

### Question answering

`/ask` and `/askall` use local keyword matching to select at most three transcript passages, then send those passages to OpenRouter. Answers include source links. This is lexical retrieval, not semantic search; try different keywords when no passages match. Questions have their own single worker, a five-job limit, and a persisted 30-second per-user cooldown. The client makes one request with no application retry; it does not use summary routing or the summary price caps.

### Recorded quality evaluation

Earlier local-model evaluation compared saved videos of 5:31, 13:29, 3:49:33, and 4:15:37 against independent full-transcript reference notes. The fast `qwen3:4b-instruct-2507-q4_K_M` produced factual and timestamp errors, misread sarcasm, omitted important middle topics, and failed one long reduction. The revised 8B recipe improved short-video coverage but still made factual mistakes. Revised 8B processing was not evaluated on the long recordings.

Treat local summaries as drafts to check against the transcript. Full source coverage and larger context do not guarantee accurate output. These historical checks do not establish cloud quality: no paid OpenRouter generation was run during the initial cloud integration. The later cloud/menu/receipt changes were checked for syntax and startup, not covered by a newly completed end-to-end test run.

## Whisper and audio downloads

Automatic Whisper starts only after definitively missing captions (a disabled-captions response with no tracks in metadata) or a successful empty caption result. Caption network errors, rate limits, and other exceptions stop the job instead. With Whisper disabled, a successful missing-caption path can still save metadata and comments. A failed job preserves previously saved content.

Whisper uses multilingual `medium`, CPU int8, and automatic language detection. It transcribes the original speech rather than translating it. Model weights persist in `data/models`. First use downloads weights; CPU transcription can take substantial time. Live/upcoming streams are rejected. The result retains segment timestamps, language, and provenance such as `faster-whisper:medium`.

To force Whisper, send a link with `-w` / `-whisper` as a separate token. This bypasses captions even for an archived video and even when automatic fallback is disabled. A successful result replaces the saved transcript. The request still uses the shared queue and block guards, with a 60-second per-video minimum instead of the normal one-hour transcript refresh cooldown.

Audio URLs are resolved after model initialization to avoid using stale signed URLs. The image includes Deno 2.6.0, yt-dlp with EJS scripts, FFmpeg, and the bgutil plugin. Downloads try the default client first, then the mweb client with the internal PO-token provider only for eligible extraction/media errors. Each metadata/audio extraction phase has at most two strategies, separated by three seconds; downloader retries remain zero. Restrictions such as private/geo/DRM/age/login access, explicit bot blocks, and 429 are terminal. Access to every video cannot be guaranteed.

A fallback client may use a combined video/audio format up to 360p when audio-only formats are unavailable. Downloaded audio must decode successfully with PyAV; missing fragments are fatal. Verified cache entries in `data/audio-cache` are checked by size and SHA-256 before reuse. Expired/corrupt entries are not reused; old cache files may remain until later eviction. Temporary working audio is removed after processing.

The internal `pot-provider` service exposes no host port. Its Docker logging is disabled because upstream logs can contain attestation tokens. See the upstream [EJS guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS) and [PO-token guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) for extractor background.

## Request guards and failures

Repeatedly adding a saved link opens the archive. One shared download worker rejects duplicate video jobs and limits queued/running work to 20 jobs. Job starts are separated by at least 30 seconds; yt-dlp has a one-second interval between extraction requests.

Persisted cooldowns apply per video: at least 60 seconds between new jobs, five minutes for comment refresh, and one hour for ordinary transcript refresh. A terminal job error classified as a bot/IP/rate block or eligible 403 activates a 15-minute global pause. Queued work stops without further YouTube calls and requires manual resubmission. A restriction on a single private/geo video does not itself pause unrelated videos.

There are no automatic whole-job retries. The bounded metadata/audio and cloud-summary fallbacks described above are explicit exceptions within a job. Interrupted jobs are marked as errors after restart. Status polling, exports, and cached redelivery do not trigger YouTube requests. These controls limit load; they do not guarantee freedom from service restrictions.

## Operations, logs, and backup

Run commands from the directory containing the deployment's Compose file:

```bash
docker compose ps
docker compose logs --tail=100 yt-archive
curl --fail http://localhost:18080/healthz
```

`/healthz` checks that the web process responds; it does not verify Telegram, YouTube, Ollama, or OpenRouter connectivity. Application logs persist at `data/logs/archive.log`, rotated at 2 MB with four backups. They include sanitized errors and processing stages. Credentials and URLs are redacted; transcript text, cookies, and prompts are not intentionally logged. Container build/startup output is also available in Docker logs.

Keep **one Gunicorn worker and one application instance per data directory**. In-process queues and Telegram polling are not coordinated across multiple workers or replicas. The supplied command uses one worker with eight threads.

To back up, wait for active jobs to finish, stop the application, and copy `data` plus `.env` to a protected location. For example:

```bash
docker compose stop yt-archive
# Copy ./data and ./.env to your chosen backup location while the app is stopped.
docker compose start yt-archive
```

`data/library.db` contains transcripts, comments, bot selections/IDs, job state, and summary caches. The directory also holds model weights, audio caches, and logs. Preserve `.env` separately because it contains credentials. Restore with the application stopped. Recreating containers preserves the bind-mounted data; changing the project directory without copying data opens a different archive.

`docker compose down` stops/removes the containers; `docker compose up -d` starts them again. If jobs were active during a restart, request them again manually.

## Development and validation

See [AGENTS.md](AGENTS.md) for the architecture map, operational invariants, and contributor guidance. The image copies `app/` to `/app`; it does not include `tests/`.

Build an explicitly named test image and run the existing Python suite without network access or production data:

```bash
docker build -t yt-archive:test .
docker run --rm --network none \
  -e TELEGRAM_BOT_ENABLED=false \
  -e DATA_DIR=/tmp/yt-archive-tests \
  -v "$PWD/tests:/tests:ro" \
  yt-archive:test python -m unittest discover -s /tests -v
```

The image build needs network access for dependencies. The test container does not receive `.env` or the production data volume. These are instructions for running the existing suite, not a claim that every test passes against the latest features.

Browser helper checks use Node.js and mocked browser objects:

```bash
node --input-type=module -e "import('./tests/test_copy.mjs').then(m => m.runTests()).then(console.log)"
node --input-type=module -e "import('./tests/test_progress.mjs').then(m => m.runTests()).then(console.log)"
```

The configuration-only bot check does not poll Telegram or make API requests:

```bash
docker compose run --rm --no-deps yt-archive python -m telegram_bot
```

`tests/manual_audio_matrix.py --report PATH` is an explicit live diagnostic, outside unittest discovery. It needs the application import path, archive database, and provider URL; it respects the shared pause and 30-second interval. Use it only when live download testing is intended. Its injected first-path 403 tests fallback mechanics with a real second download, not the bypass of a real access restriction. Fixture availability can change; record observed outcomes rather than assuming old labels remain correct.

PyAV is pinned to 18.1.0 because faster-whisper 1.2.1 uses an API removed in PyAV 19. Keep the compatibility check in `tests/test_audio_download.py` when changing these dependencies.
