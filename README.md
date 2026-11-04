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

## Telegram bot scaffold

The scaffold is in `app/telegram_bot/`:

- `config.py`: environment validation and allowed Telegram user IDs; token excluded from configuration repr.
- `transport.py`: explicit `getMe`, `getUpdates`, and restricted `sendMessage` calls; no automatic retry, no token-bearing URLs in raised errors.
- `handlers.py`: private-message allowlist and an `ArchiveGateway` contract for the next integration step.
- `__main__.py`: offline configuration check.

**This stage does not start a bot.** There is no polling loop, webhook, or command dispatcher yet; setting `TELEGRAM_BOT_ENABLED=true` only enables validation/use of the explicit adapter. The application makes no Telegram requests automatically. Future commands must reuse the existing archive queue, cache and request guards in the same web worker, rather than launching a separate YouTube fetch queue.

Store settings in `/home/artem/Documents/Codex/yt-archive/.env` on this machine (or `.env` in your project directory after moving it):

```dotenv
TELEGRAM_BOT_ENABLED=false
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USER_IDS=
```

Put the token obtained from [@BotFather with `/newbot`](https://core.telegram.org/bots/tutorial#obtain-your-bot-token) after `TELEGRAM_BOT_TOKEN=`. Put your numeric Telegram user ID after `TELEGRAM_ALLOWED_USER_IDS=`; multiple IDs are comma-separated. These are user IDs, not `@usernames`, channel IDs or bot IDs. An empty allowlist cannot be enabled. Keep the flag `false` until the next integration step. Telegram `api_id` and `api_hash` are not used by this Bot API scaffold.

`.env.example` is a credential-free template. Do not copy it over an existing `.env`; merge the needed entries instead. `.env` is excluded from Git and the Docker build context, and its local permissions are 600. Do not put tokens in source files or messages. Compose reads the values from `.env` and passes them as runtime environment variables; applying changed values requires recreating the service. Avoid posting `docker compose config` output, as it can contain resolved secrets.

Validate the configuration offline without connecting to Telegram:

```bash
docker compose build
docker compose run --rm --no-deps yt-archive python -m telegram_bot
```

A real connection check and starting the message receiver are the next step. Long polling is the intended approach for the laptop; it will not require exposing a webhook to the internet. Official API reference: https://core.telegram.org/bots/api#getupdates .
