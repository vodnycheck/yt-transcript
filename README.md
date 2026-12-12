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

## Telegram bot and OpenRouter

The bot uses long polling in the existing single Gunicorn worker. No public webhook or additional port is needed. It shares the web archive, download queue, cooldowns and YouTube request guards. Keep one worker. All permitted users can access the same saved archive.

Configure `/home/artem/Documents/Codex/yt-archive/.env`:

```dotenv
TELEGRAM_BOT_ENABLED=true
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USER_IDS=
OPENROUTER_API_KEY=
OPENROUTER_MODEL=
AI_AUTO_SUMMARY=true
```

Obtain the bot token from [@BotFather](https://core.telegram.org/bots/tutorial#obtain-your-bot-token). The allowlist contains numeric user IDs separated by commas. Only private messages from those IDs are accepted. Set the exact model ID from your OpenRouter account in `OPENROUTER_MODEL`; no model is selected automatically. Both the key and model are required for AI. Without them, links and status still work. The delivered configuration keeps Telegram disabled.

Apply changes with `docker compose up -d --build`. `.env` is ignored by Git and Docker build context; never copy `.env.example` over existing credentials. Offline validation: `docker compose run --rm --no-deps yt-archive python -m telegram_bot`.

### Commands and flow

- `/transcript [VIDEO_ID]`: send two saved UTF-8 `.txt` transcripts: `-transcript-timestamps.txt` with timestamps and `-transcript.txt` with plain text, without another YouTube request. A file is also sent automatically on completion, or immediately for a saved video; absent transcripts produce a message.
- Send a YouTube URL: select the video, return status, enqueue a new video using the shared guarded queue. Existing videos are reused without another YouTube request.
- Status changes are read from local SQLite after long polls (roughly every 10 seconds). Completion/errors are sent to Telegram. With AI configured, completion also queues a summary. `AI_AUTO_SUMMARY=false` disables automatic summaries.
- `/status [VIDEO_ID]`: current status, defaulting to the selected video.
- `/videos`: latest 20 saved videos; `/use VIDEO_ID`: select a saved video.
- `/summary [VIDEO_ID]`: summarize the saved transcript.
- `/ask question` or ordinary text: ask about the selected video.
- `/askall question`: retrieve relevant passages across the archive and answer with source links.

Selected videos, pending status watches and the processed-update cursor survive restarts. Updates/notifications are claimed before side effects to avoid replay: a crash at that point can lose a reply, so request `/status` manually. After Telegram/network errors (including laptop sleep), polling resumes with exponential delays of 2–60 seconds; rate-limit retry_after is respected. Invalid credentials and conflicting receivers are checked at most once every five minutes. Logs include the error class and HTTP status, without tokens. Outgoing messages/files and already claimed actions are never automatically replayed; if delivery failed, request /transcript again. AI errors are returned to the user without automatic retries. AI tasks are not replayed after restart. One AI worker, at most five queued/running jobs and a persisted 30-second per-user cooldown limit requests.

AI operates on saved transcripts only, never downloads videos or comments. It sends transcript excerpts and titles to OpenRouter; comments and Telegram identity are not included. Summaries cover the transcript in chunks and combine partial summaries (maximum 32 parts, otherwise an explicit error). Answers and partial summaries are cached by model and request content, so changed transcripts produce new cache entries. Questions use local keyword matching and at most three transcript passages; rephrase keywords if nothing matches. This is lexical retrieval, not semantic embeddings, and can miss differently worded or translated passages. Transcript contents are treated as source data rather than instructions. Source links identify the supplied passages; generated answers still depend on the chosen model.

OpenRouter uses [chat completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request); Telegram uses [getUpdates](https://core.telegram.org/bots/api#getupdates). No live requests are made by disabled integrations. Runtime modules: `telegram_bot/runtime.py` and `telegram_bot/ai.py`.

## Local Whisper fallback

When YouTube captions are definitively disabled (and metadata has no caption tracks), or a caption request succeeds with an empty result, `faster-whisper` transcribes downloaded audio locally. Network errors, rate limits, blocked requests, or other caption exceptions never trigger fallback. Audio uses the existing metadata and downloader retry guards. The shared single job queue prevents parallel transcription jobs.

Defaults: `WHISPER_ENABLED=true`, multilingual `WHISPER_MODEL=medium`, CPU int8, `WHISPER_CPU_THREADS=4`. The model is downloaded on first use into `data/models`, retained across container recreation, and loaded in RAM per transcription. No API key or GPU is required. Initial download and CPU inference may take time. Language is auto-detected and the original speech is transcribed, not translated. Temporary audio is deleted on success or error. Results use the usual transcript cache, timestamps, web exports and both Telegram files; provenance is stored as `faster-whisper:medium`. Live/upcoming streams are rejected. `WHISPER_ENABLED=false` disables fallback. Errors require a manual retry; existing archived videos are not automatically reprocessed.

Implementation reference: [faster-whisper](https://github.com/SYSTRAN/faster-whisper).

### Force Whisper for testing in Telegram

Send `https://www.youtube.com/watch?v=VIDEO_ID -w` (or `-whisper`). Flags are separate whitespace-delimited tokens, before or after the link. The bot bypasses YouTube captions and enqueues local Whisper, even for an archived video and even if automatic fallback is disabled. A successful result replaces the selected video's saved transcript and provenance; errors keep its previous transcript. The explicit test mode uses the shared queue, global network pause/block guards, and a 60-second per-video minimum instead of the normal one-hour transcript cooldown. It never bypasses an active job or a YouTube restriction. Ordinary links continue to reuse saved results.
