# yt-archive

Локальный архив транскриптов и комментариев YouTube. Приложение работает на Ubuntu в Docker, интерфейс открывается в браузере на ноутбуке и в домашней сети.

## Запуск на Ubuntu

Нужны Docker Engine и Docker Compose plugin. В каталоге `yt-archive` выполните:

```bash
mkdir -p data
docker compose up -d --build
```

Откройте [http://localhost:18080](http://localhost:18080). Чтобы открыть интерфейс с другого устройства в той же сети, используйте `http://IP-АДРЕС-НОУТБУКА:18080`. IP можно узнать командой `hostname -I`.

Остановка и повторный запуск:

```bash
docker compose down
docker compose up -d
```

База и архив лежат в `./data/library.db` и сохраняются при пересборке контейнера. Для резервной копии остановите приложение и скопируйте папку `data`.

## Использование

1. Вставьте ссылку на YouTube или YouTube Shorts в поле на главной и нажмите «Сохранить».
2. Приложение загрузит сведения о ролике, доступные субтитры и комментарии. Пока идёт загрузка, страница обновляется сама.
3. Откройте ролик из списка, переключайтесь между транскриптом и комментариями. Транскрипт можно скачать в TXT, комментарии — в JSON.

Язык указывать не нужно. По умолчанию приложение выбирает субтитры на языке оригинального аудио из метаданных YouTube. Среди дорожек на этом языке предпочитается авторская, затем автоматическая. Если язык оригинала определить не удалось или подходящей дорожки нет, используется доступная дорожка другого языка. Выбранный язык сохраняется рядом с транскриптом. Если у видео нет доступных субтитров, приложение всё равно сохраняет метаданные и комментарии.

## Настройки

Настройки задаются переменными окружения в `docker-compose.yml`:

- `WEB_PORT` — порт на ноутбуке, по умолчанию `18080`.
- `TRANSCRIPT_LANGS` — необязательный список приоритетных языков через запятую. По умолчанию `auto`; например, `ru,en` сначала выберет русский, затем английский, но если их нет — возьмёт доступную дорожку.
- `MAX_COMMENTS` — ограничение количества комментариев, по умолчанию `300`. Значение `all` запрашивает все комментарии и может заметно увеличить время загрузки.
- `COOKIES_FILE` — необязательный путь к Netscape-файлу cookies внутри контейнера. Если YouTube требует вход, поместите файл в `./data/cookies.txt` и раскомментируйте настройку `COOKIES_FILE` в Compose.

Для пересборки после изменения файлов:

```bash
docker compose up -d --build
```

## Примечания

- Субтитры и комментарии получает `yt-dlp` и YouTube Transcript API. YouTube может ограничивать запросы, менять доступность дорожек или требовать cookies; в таком случае откройте страницу ролика и нажмите «Обновить».
- `MAX_COMMENTS` ограничивает только первоначальную загрузку. На вкладке комментариев можно расширить архив или запросить все доступные комментарии.
- Веб-интерфейс рассчитан на личное использование в доверенной локальной сети. Порт не следует открывать напрямую в интернет.

## Ошибки и повторные попытки

Автоматические повторы отключены в приложении и настройках yt-dlp. При ошибке запросов загрузка останавливается; резервный способ после сбоя не запускается. Ошибка отображается на странице ролика, а предыдущие сохранённые данные остаются без изменений. Повтор запускается только кнопкой «Повторить вручную» через явное ручное обновление. Незавершённые задания после перезапуска помечаются ошибкой и автоматически не запускаются. По умолчанию обрабатывается один ролик одновременно. При ограничении доступа со стороны YouTube следует прекратить запросы и подождать перед ручным повтором.

## Управление комментариями и большой архив

- «Актуализировать комментарии» обновляет тексты, оценки и другие данные в загруженной части архива, добавляя новые записи. Сохранённые комментарии, которые не встретились в новом ответе YouTube, сохраняются в архиве.
- «Скачать ещё 300» увеличивает глубину просмотра на 300 и добавляет не более 300 новых комментариев за одно действие. yt-dlp повторно читает начало списка с увеличенным лимитом: сохранённого курсора продолжения у используемого интерфейса нет. Порядок популярных комментариев может меняться; точный состав следующей порции не гарантируется.
- «Скачать все» получает все доступные комментарии и ответы в фоне. Это может занять долгое время. После успешной полной загрузки повторная кнопка блокируется; для поиска новых комментариев используйте актуализацию.
- Все три операции работают только с комментариями и не запрашивают транскрипт. Записи объединяются по ID без дублей.
- В базе комментарии хранятся отдельными индексированными строками с ID родителя. Старый JSON переносится автоматически при запуске. На странице показываются 20 веток с тремя ответами для предварительного просмотра; большая ветка открывается отдельно с пагинацией по 100 ответов. Браузер не загружает весь архив и транскрипт одновременно на вкладке комментариев.

## Защита от лишних запросов

Повторное добавление сохранённой ссылки открывает локальный архив. Двойные нажатия и одновременная загрузка транскрипта и комментариев одного ролика блокируются. Одна общая очередь выполняет задания последовательно; новые задания обращаются к YouTube не чаще раза в 30 секунд. Между запросами yt-dlp установлен интервал 1 секунда. Очередь ограничена 20 заданиями.

Для одного ролика любой новый запрос возможен не чаще раза в минуту, актуализация комментариев — не чаще раза в 5 минут, полное обновление ролика с транскриптом — не чаще раза в час. Время попыток хранится в SQLite и не сбрасывается после перезапуска. Обнаружение 429, блокировки IP, проверки на бота или 403 включает общую паузу на 15 минут: задания из очереди останавливаются без отправки запросов, возобновление возможно только вручную. Это ограничение нагрузки не гарантирует отсутствие ограничений YouTube.

## Копирование транскрипта

Кнопка «Скопировать текст» копирует весь сохранённый транскрипт без таймкодов и без окон отправки. Фильтр текста не ограничивает копируемое содержимое. Подтверждение отображается под панелью действий. При недоступности Clipboard API (например, через HTTP в локальной сети) используется резервное копирование браузера. Если и оно запрещено, текст выделяется для ручного копирования, а на странице появляется сообщение. Новые запросы к YouTube не выполняются.

## Проверки

Python-проверки запускаются внутри образа без сети и рабочей базы:

```bash
docker compose build
docker run --rm --network none -v "$PWD/tests:/tests:ro" yt-archive-yt-archive python -m unittest discover -s /tests -v
```

Сценарии копирования находятся в `tests/test_copy.mjs` (экспорт `runTests` для Node.js).

## Статус загрузки и время обновления

На странице ролика видны этап, длительность и время изменения статуса: очередь → ожидание интервала → данные ролика → комментарии → обработка → субтитры (только при полной загрузке) → сохранение → готово или ошибка. При загрузке комментариев показывается номер страницы из событий yt-dlp, без предположительных процентов. Активные статусы на главной и странице ролика проверяются раз в 3 секунды только через локальный `/v/<id>/status`; при завершении страница однократно обновляется. Если локальная проверка статуса не удалась, она прекращается до ручного обновления страницы и не запускает новую загрузку.

«Комментарии — обновлено» отображает время последнего успешного сохранения, включая часы, минуты, секунды и обозначение часового пояса. По умолчанию `DISPLAY_TIMEZONE=Europe/Warsaw`; можно изменить его в Compose. При ошибке дата успешного обновления не меняется. В базе время хранится в UTC, для старых записей без отдельной отметки используется дата и время сохранения ролика.

## Interface languages

English is the default UI language. Use the English / Русский buttons in the header to switch languages. The choice is saved in an HttpOnly, SameSite=Lax browser cookie for one year. Interface language does not affect caption selection, saved transcripts, comments, or exports. Status polling uses the same language cookie; existing application status messages are translated when displayed. Raw upstream technical errors and user content retain their original wording. English dates use YYYY-MM-DD, Russian dates use DD.MM.YYYY; the configured time zone is unchanged.

## Telegram bot, local summaries and OpenRouter

The bot uses long polling in the existing single Gunicorn worker. No public webhook or additional port is needed. It shares the web archive, download queue, cooldowns and YouTube request guards. Keep one worker. All permitted users can access the same saved archive.

Configure `/home/artem/Documents/Codex/yt-archive/.env`:

```dotenv
TELEGRAM_BOT_ENABLED=true
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USER_IDS=
OPENROUTER_API_KEY=
OPENROUTER_MODEL=google/gemini-3.8-flash
OPENROUTER_SUMMARY_MODEL=google/gemini-3.8-flash
OPENROUTER_SUMMARY_FALLBACK_MODEL=anthropic/claude-sonnet-5.5
SUMMARY_BACKEND=auto
SUMMARY_LOCAL_MAX_BYTES=20000
OPENROUTER_SUMMARY_MAX_COST_USD=2.00
AI_AUTO_SUMMARY=true
```

Obtain the bot token from [@BotFather](https://core.telegram.org/bots/tutorial#obtain-your-bot-token). The allowlist contains numeric user IDs separated by commas. Only private messages from those IDs are accepted. Create an API key at [OpenRouter settings](https://openrouter.ai/settings/keys) and paste it into `OPENROUTER_API_KEY` in the running deployment’s `.env`. Models are already selected: Gemini 3.8 Flash for questions and ordinary cloud summaries, Claude Sonnet 5.5 for summary fallback and quality mode. Explicit local summaries do not require keys. In auto mode, long transcripts require the cloud key; missing credentials produce an explicit error. The delivered configuration keeps Telegram disabled.

Apply changes with `docker compose up -d --build`. `.env` is ignored by Git and Docker build context; never copy `.env.example` over existing credentials. Offline validation: `docker compose run --rm --no-deps yt-archive python -m telegram_bot`.

### Commands and flow

Send `/menu` or `/start` to show the persistent button menu: **Мои видео**, **Саммари**, **Статус**, **Транскрипт**, **Помощь**. `/videos` lists every saved entry through pages of eight; use the arrow buttons or `/videos 2`. Each entry has a stable short ID, e.g. `#12`, a video card and a summary button. Video cards offer auto, local, Gemini and Sonnet modes, transcript download and status.

A plain video link does not request a summary. After its transcript arrives the bot returns the short ID, `/summary 12` command and a summary button. You can request the summary later, including after a restart. `/summary 12 -quality` selects Sonnet; `/summary 12 -cloud` selects Gemini; `/summary 12 -local` stays local. Original YouTube IDs/URLs still work. Short numeric IDs are resolved within the sender's saved list.

For this personal deployment with one permitted Telegram user, the list includes existing web uploads. With several permitted users, the list contains each user's remembered links/selections; this does not change the existing shared web archive or its access model.

Summary delivery consists of the summary text, a TXT file, and a **separate processing-information message**: video ID, actual model/service, wall time excluding the queue, token usage, API-reported cost, cache use, routing reason and creation time. Local inference has no OpenRouter charge. Cached redelivery explicitly costs $0 for the new request and labels earlier generation statistics. Missing API billing information is shown as unknown or partial, never as an estimated actual charge. Model-generated explanations are not used to determine model identity or billing.

- `/transcript [VIDEO_ID]`: send two saved UTF-8 `.txt` transcripts: `-transcript-timestamps.txt` with timestamps and `-transcript.txt` with plain text, without another YouTube request. A file is also sent automatically on completion, or immediately for a saved video; absent transcripts produce a message.
- Send a YouTube URL: select the video, return status, enqueue a new video using the shared guarded queue. Existing videos are reused without another YouTube request.
- Status changes are read from local SQLite after long polls (roughly every 10 seconds). Completion/errors are sent to Telegram. Add `-s` / `-summary` to request an asynchronous summary after both transcript files have been delivered. Summaries are opt-in; `AI_AUTO_SUMMARY` no longer controls Telegram summary delivery.
- `/status [VIDEO_ID]`: current status, defaulting to the selected video.
- `/videos`: latest 20 saved videos; `/use VIDEO_ID`: select a saved video.
- `/summary [VIDEO_ID] [-local|-cloud|-quality]`: request or retrieve a saved-transcript summary. A link with `-s` accepts the same mode flags.
- `/ask question` or ordinary text: ask about the selected video.
- `/askall question`: retrieve relevant passages across the archive and answer with source links.

Selected videos, pending status watches and the processed-update cursor survive restarts. Updates/notifications are claimed before side effects to avoid replay: a crash at that point can lose a reply, so request `/status` manually. After Telegram/network errors (including laptop sleep), polling resumes with exponential delays of 2–60 seconds; rate-limit retry_after is respected. Invalid credentials and conflicting receivers are checked at most once every five minutes. Logs include the error class and HTTP status, without tokens. Outgoing messages/files and already claimed actions are never automatically replayed; if delivery failed, request /transcript again. AI errors are returned to the user without automatic retries. AI tasks are not replayed after restart. One AI worker, at most five queued/running jobs and a persisted 30-second per-user cooldown limit requests.

Question answering operates on saved transcripts only and sends selected excerpts to OpenRouter; comments and Telegram identity are not included. Cloud summaries send the full saved transcript and video title/ID to OpenRouter. Explicit local mode keeps inference on this machine. Answers and summaries are cached by model and request content, so changed transcripts produce new cache entries. Questions use local keyword matching and at most three transcript passages; rephrase keywords if nothing matches. This is lexical retrieval, not semantic embeddings, and can miss differently worded or translated passages. Transcript contents are treated as source data rather than instructions. Source links identify the supplied passages; generated answers still depend on the chosen model.

OpenRouter uses [chat completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request); Telegram uses [getUpdates](https://core.telegram.org/bots/api#getupdates). No live requests are made by disabled integrations. Runtime modules: `telegram_bot/runtime.py` and `telegram_bot/ai.py`.

## Local Whisper fallback

When YouTube captions are definitively disabled (and metadata has no caption tracks), or a caption request succeeds with an empty result, `faster-whisper` transcribes downloaded audio locally. Network errors, rate limits, blocked requests, or other caption exceptions never trigger fallback. Audio resolves fresh signed stream URLs immediately before downloading, after model initialization, and uses the existing downloader retry guards. The shared single job queue prevents parallel transcription jobs.

Defaults: `WHISPER_ENABLED=true`, multilingual `WHISPER_MODEL=medium`, CPU int8, `WHISPER_CPU_THREADS=4`. The model is downloaded on first use into `data/models`, retained across container recreation, and loaded in RAM per transcription. No API key or GPU is required. Initial download and CPU inference may take time. Language is auto-detected and the original speech is transcribed, not translated. Working audio files are deleted on success or error; validated cache copies can be reused as described below. Results use the usual transcript cache, timestamps, web exports and both Telegram files; provenance is stored as `faster-whisper:medium`. Live/upcoming streams are rejected. `WHISPER_ENABLED=false` disables fallback. Errors require a manual retry; existing archived videos are not automatically reprocessed.

Implementation reference: [faster-whisper](https://github.com/SYSTRAN/faster-whisper).

### Force Whisper for testing in Telegram

Send `https://www.youtube.com/watch?v=VIDEO_ID -w` (or `-whisper`). Flags are separate whitespace-delimited tokens, before or after the link. The bot bypasses YouTube captions and enqueues local Whisper, even for an archived video and even if automatic fallback is disabled. A successful result replaces the selected video's saved transcript and provenance; errors keep its previous transcript. The explicit test mode uses the shared queue, global network pause/block guards, and a 60-second per-video minimum instead of the normal one-hour transcript cooldown. It never bypasses an active job or a YouTube restriction. Ordinary links continue to reuse saved results.

## Summaries: Ollama and OpenRouter

Send `https://www.youtube.com/watch?v=VIDEO_ID -s` or `-summary`. Combine with `-w` / `-whisper` to force Whisper first. For a video link, the bot sends both transcript files before queueing inference. Later it sends the summary as Telegram text and a `-summary.txt` file, followed by separate processing details. `/summary ID` uses the saved source without downloading it again or resending the transcript files. `/status [ID]` includes backend, actual model, route/fallback reason, queue/running/done/error state, current stage, part counts and last update (UTC). Status reads only SQLite, without generating anything.

### Routing and controls

- Default `SUMMARY_BACKEND=auto`: at most `SUMMARY_LOCAL_MAX_BYTES=20000` UTF-8 bytes of timestamped transcript use Ollama. Larger transcripts go directly to Gemini; this is a configurable source-size threshold, not a quality guarantee or a fixed video-duration limit.
- If local processing fails in auto mode and an OpenRouter key exists, cloud summarization starts from the original full transcript, not the failed local notes. `-local` explicitly disables cloud fallback.
- `-cloud` uses Gemini first, with one Sonnet fallback. `-quality` uses Sonnet directly. Global modes `local`, `cloud`, `quality` can also be selected through `SUMMARY_BACKEND`.
- At most two explicit paid requests per summary job; no hidden provider retries (`allow_fallbacks=false`). Network failures/timeouts, 408/429/5xx, structured refusal and empty/incomplete responses can move to the second model. 400/401/402/403 and invalid configuration stop. A refusal written as ordinary prose and factual mistakes are not reliably detected automatically.
- Each inference request has a 300-second read timeout. Source plus framing/output is bounded conservatively against a 1,000,000-token context. Our 3–4-hour fixture transcripts fit; larger sources fail explicitly, without truncation. No old 32-part cloud limit remains.
- Cloud price ceilings: `OPENROUTER_SUMMARY_MAX_INPUT_PRICE=2.00`, `OPENROUTER_SUMMARY_MAX_OUTPUT_PRICE=10.00` USD per million tokens, enforced through provider routing. `OPENROUTER_SUMMARY_MAX_COST_USD=2.00` is a conservative total reservation per job across both attempts, not the expected bill. UTF-8 byte upper bounds and the full 8192-token generation cap are reserved before each call; a timed-out attempt remains reserved because it may be billable. Provider pricing must fit these ceilings. Actual invoice charges depend on provider accounting and tokenization.
- Completed cloud responses are cached by source, prompt and model. Active jobs for the same video are not duplicated; failed videos have a 60-second manual-retry cooldown. Interrupted jobs and failed deliveries are not automatically replayed.

Examples:

```text
https://www.youtube.com/watch?v=VIDEO_ID -s
https://www.youtube.com/watch?v=VIDEO_ID -s -cloud
/summary VIDEO_ID -quality
/summary VIDEO_ID -local
/status VIDEO_ID
```

Source for GitHub is `/home/artem/Documents/Codex/yt-transcript`; the running Docker deployment, credentials and data are in `/home/artem/Documents/Codex/yt-archive`. Code/config changes are synchronized to the deployment; `.env` and `data/` remain local and ignored by Git.

This laptop has an existing Ollama service listening on `172.17.0.1:11434` (Docker bridge). Runtime config: `OLLAMA_URL=http://172.17.0.1:11434`, `OLLAMA_SUMMARY_MODEL=qwen3:8b`. For a different machine set the address to one the container can reach. The host service and models remain outside this application's container. No service binding was changed. Do not expose unauthenticated Ollama to the public internet.

Hardware inspection: 64 GB RAM, i7-10850H. `nvidia-smi` currently reports an NVML driver/library mismatch, but Ollama itself does use CUDA: the tested 8B/8K context partially offloads to GPU, while 4B/8K fits fully. Existing models: custom `qwen-5:latest`, `qwen-8-mtp:latest`, `my-qwen:latest` (reported as 27.3B Qwen-family variants) and `richardyoung/gpt-oss-20b-abliterated:latest` (20.9B MoE). The default remains official **qwen3:8b** (~5.2 GB). The existing larger models have not been compared on this archive. The fast `qwen3:4b-instruct-2507-q4_K_M` was tested but is not the default because it made substantial factual errors. The alias `qwen3:4b` resolves to a different thinking variant; do not treat these as the same model. No GPU is required. Original model references: [Qwen3 model library](https://ollama.com/library/qwen3:8b), [Ollama API](https://docs.ollama.com/api/chat).

Long transcripts (including 3–4-hour videos) are processed completely in UTF-8 bounded parts (20,000 bytes), without a fixed 32-part limit. Each part is summarized, then all partial summaries are combined hierarchically into a final Russian summary. Recipe `summary-v4` uses exact `HH:MM:SS` source anchors and asks the model to preserve late corrections, negation, attribution and themes throughout the video. This reduces known failure modes but does not guarantee factual accuracy. Output truncation or budget overflow produces an explicit error instead of accepting an incomplete response. Progress counts parts, not a time estimate.

Context defaults conservatively to 32,768 tokens. For the two tested official Qwen variants, an optional SHA-256-verified tokenizer allows an 8,192/16,384/32,768 context according to the actual framed prompt plus output budget. The verified tokenizer is already installed on this laptop at `data/tokenizers/qwen3-instruct-2507-tokenizer.json`. Its SHA-256 is `aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4`. To reproduce the optimization, save the official [pinned tokenizer JSON](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/resolve/cdbee75f17c01a7cc42f958dc650907174af0554/tokenizer.json) at that path. The tested official 8B tokenizer is byte-identical. Missing, invalid or unknown-model tokenizers retain the conservative path. Output caps are 1,400 tokens per partial and 3,200 for the final; Qwen3 8B uses `think=false`.

Quality checks cover actual 5:31, 13:29, 3:49:33 and 4:15:37 saved videos, compared with independent full-transcript reference notes. Full input coverage alone did not ensure useful output: the fast 4B model invented numbers/timestamps, reversed a sarcastic conclusion, and omitted major middle topics from a four-hour recording. One long reduction failed explicitly. Local summaries should be treated as drafts for checking against the transcript, especially for technical claims and long recordings. A larger context is not itself a quality fix. These were local-model quality checks; cloud quality on these sources has not yet been measured. No paid OpenRouter test calls were made during cloud integration.

One separate summary worker handles at most five queued/running jobs, leaving the bot and YouTube queue responsive. Partial results and final summaries are cached in SQLite by model, prompt version and source content. Restarted jobs are marked interrupted, not automatically regenerated; `/summary` retries manually and reuses cached parts. Failed Telegram deliveries are not automatically replayed; repeat `/summary` to resend cached output. In explicit local mode, transcript inference stays on this machine. Cloud mode sends source text to OpenRouter; the resulting messages/files are delivered to Telegram. Existing `/ask` and `/askall` retain their OpenRouter backend.

## YouTube audio download diagnostics

The image includes Deno 2.6.0 and `yt-dlp[default]` (including its compatible EJS challenge scripts). These are required by the current YouTube extractor; see the [official EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS). Audio extraction runs fresh after model loading rather than reusing signed URLs from an earlier metadata/comment request. A job uses at most two explicit strategies: default client + EJS, then (only for recoverable format/signature/media-403 errors) mweb + a local PO-token provider. Downloader retries stay at zero. Private/geo/DRM/age/login restrictions, explicit bot blocks and 429 stop immediately. A 403/429 still stops the job and activates the shared pause; this setup cannot guarantee access to every video.

Persistent operational logs: `data/logs/archive.log`, rotated at 2 MB with four backups. They survive container recreation. URLs and Telegram/Bearer credentials are redacted; warnings, exception stacks, video IDs, audio byte counts and Whisper stages are recorded. Transcript text, cookies and model prompts are not intentionally logged. The UI/SQLite retains a sanitized final error. Container startup/pip output remains in Docker logs.

### Audio recovery and cache

Compose runs `pot-provider` (bgutil 2.0.2) on the internal Docker network only, without published ports. The matching yt-dlp plugin is pinned. Provider Docker logging is disabled because its upstream logs contain attestation tokens; the application's cleaned diagnostics remain enabled. The [yt-dlp PO-token guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) recommends the mweb + PO-token approach. Default extraction is preferred; fallback is bounded, separated by a pause, and never attempts private access, regional bypass, DRM removal, account/cookie harvesting, or IP rotation. If no audio-only format exists on the fallback client, a combined video+audio format up to 360p is acceptable for local audio decoding. FFmpeg is included for container/stream handling.

Successful downloads are checked with PyAV for a decodable audio stream. Missing fragments are fatal rather than silently skipped. Audio cache: `data/audio-cache`, usable for `AUDIO_CACHE_TTL_HOURS=48`, with `AUDIO_CACHE_MAX_MB=2048` quota and oldest-file eviction on write. Cached size and SHA-256 are checked before reuse; corrupted or expired entries are not used. Cache retention avoids downloading the same audio again when retrying Whisper/model tests. Cached copies may remain until later eviction. Delete that directory to force fresh audio. The metadata/caption and audio strategies use fresh extraction URLs and respect the shared task interval; bot/rate blocks pause the archive, whereas a single private/geo-restricted video does not pause unrelated videos.

PyAV is pinned to 18.1.0: faster-whisper 1.2.1 passes `metadata_errors`, removed in PyAV 19 ([upstream issue](https://github.com/SYSTRAN/faster-whisper/issues/1589)). A real WAV decode through faster-whisper is included in offline tests to catch this incompatibility.

### Reproducing audio checks

`tests/test_audio_download.py` uses no network and covers bounded fallback, unavailable provider, terminal restrictions, cache/hash/expiry, real audio decoding, missing-fragment policy, and blocking classification. Run the existing suite in an isolated Docker container with `--network none`.

`tests/manual_audio_matrix.py --report PATH` is an explicit live test, never part of unittest discovery. It needs the application import path, shared archive DB and provider URL; uses no account cookies, checks the shared pause and waits 30 seconds between videos. Cases include a previously failing video, normal public videos, one report of 403 in the upstream tracker, private/geo fixtures, and an explicitly labelled simulated first-path403 with a real fallback download. `--case CASE --append` reruns an individual case without hiding earlier results. Fixture access restrictions can change over time; an old DRM fixture currently returns private, so it does not prove a live DRM decode test. Test output must report observed behavior rather than assume fixture labels are still accurate.
