"""UI translations. Background jobs persist source messages, rendered per browser locale."""
import re
from flask import g, has_request_context

LANGUAGES = ('en', 'ru')
EN = {
'Используется сохранённое аудио':'Using cached audio',
'Скачивание аудио: default-ejs':'Downloading audio: default client + EJS',
'Скачивание аудио: mweb-po':'Downloading audio: mobile client + PO token',
'Распознано аудио: {seconds} с':'Audio transcribed: {seconds} s',
'Скачивание аудио':'Downloading audio','Распознавание Whisper':'Whisper transcription',
'Локальное распознавание аудио Whisper':'Local Whisper audio transcription',
'Загрузка локальной модели Whisper (при первом запуске)':'Loading local Whisper model (downloaded on first use)',
'Скачивание аудио для локального распознавания':'Downloading audio for local transcription',
'Локальное распознавание аудио; язык определяется автоматически':'Transcribing locally; language detected automatically',
'О транскрипте':'About this transcript','Метод:':'Method:',
'Субтитры YouTube через youtube-transcript-api':'YouTube captions via youtube-transcript-api',
'Неизвестно':'Unknown','Язык:':'Language:','Фрагментов:':'Segments:','Слов:':'Words:','Сохранено:':'Saved:',
'Получены готовые субтитры YouTube. Whisper и отдельное распознавание аудио не использовались. Тип субтитров (автоматические или авторские) в архиве не сохранён.':'Existing YouTube captions were retrieved. Whisper and separate audio transcription were not used. Caption type (automatic or creator-provided) was not stored in the archive.',

'Архив':'Archive','Сохранённые':'Saved videos','Найти в сохранённых':'Search saved videos','Язык интерфейса':'Interface language',
'Ссылка на ролик':'Video URL','Сохранить':'Save',
'Скачает транскрипт и комментарии и положит их в локальную базу.':'Save the transcript and comments to your local archive.',
'ошибка загрузки':'download failed','комментариев: {count}':'comments: {count}',
'По запросу «{query}» ничего не нашлось.':'No results for “{query}”.',
'Пока пусто. Вставь ссылку выше, чтобы сохранить первый ролик.':'Your archive is empty. Paste a video URL above to get started.',
'открыть на YouTube':'Open on YouTube','Повторить вручную':'Retry manually','Обновить ролик целиком':'Refresh entire video',
'Удалить из архива?':'Delete from archive?','Удалить':'Delete','Загрузка ролика остановлена:':'Video download stopped:',
'Автоматических повторов нет. Сохранённые данные не изменены. При ограничении YouTube подождите перед ручным повтором.':'No automatic retries. Saved data is unchanged. If YouTube restricted access, wait before retrying manually.',
'Статус загрузки':'Download status','Длительность:':'Elapsed:','Статус обновлён:':'Status updated:',
'Данные ролика':'Video data','Транскрипт':'Transcript','Комментарии':'Comments',
'Фильтр по тексту':'Filter text','Фильтр по тексту транскрипта':'Filter transcript text','сплошным текстом':'continuous text',
'скачать .txt':'Download .txt','с таймкодами':'With timestamps','Скопировать текст':'Copy text',
'Доступных субтитров нет.':'No captions available.',
'Актуализировать комментарии':'Refresh comments','Скачать ещё 300':'Load 300 more','Скачать все':'Load all',
'Актуализация — не чаще раза в 5 минут, расширение архива — не чаще раза в минуту. Просмотр страниц не обращается к YouTube.':'Refresh at most every 5 minutes; load more at most once a minute. Browsing saved pages does not contact YouTube.',
'Комментарии загружаются в фоне или ожидают очереди. Можно просматривать сохранённые записи. Большой архив может загружаться долго.':'Comments are downloading in the background or waiting in the queue. You can browse saved entries. Large archives may take a while.',
'Загрузка комментариев остановлена:':'Comment download stopped:',
'Автоматических повторов нет. Сохранённые комментарии не изменены.':'No automatic retries. Saved comments are unchanged.',
'Сохранено с ответами: {count}':'Saved, including replies: {count}','обновлено':'updated',
'скачать архив .json':'Download archive .json','← Все ветки комментариев':'← All comment threads',
'Страницы комментариев':'Comment pages','← Назад':'← Previous','Далее →':'Next →','Страница {page} из {pages}':'Page {page} of {pages}',
'Без имени':'Unknown author','Все ответы ({count}) →':'All replies ({count}) →','Сохранённых комментариев пока нет.':'No comments saved yet.',
'Транскрипт пока пуст.':'The transcript is empty.','Текст скопирован.':'Text copied.',
'Браузер запретил копирование. Текст выделен — нажмите Ctrl+C или выберите «Копировать».':'Your browser blocked copying. The text is selected — press Ctrl+C or choose Copy.',
'Не удалось прочитать статус. Обновите страницу вручную. Повторная загрузка не запускалась.':'Could not read the status. Refresh the page manually. No new download was started.',
'В очереди':'Queued','Ожидание интервала':'Waiting for request interval','Получение данных ролика':'Fetching video information',
'Загрузка комментариев':'Downloading comments','Обработка данных':'Processing data','Загрузка транскрипта':'Fetching transcript',
'Сохранение':'Saving','Готово':'Done','Остановлено с ошибкой':'Stopped with an error','Ожидание':'Waiting',
'Загрузка ролика':'Video download','Актуализация комментариев':'Refreshing comments','Загрузка ещё 300 комментариев':'Loading 300 more comments',
'Загрузка всех комментариев':'Loading all comments','Последняя загрузка':'Last download',
'{hours} ч {minutes} мин {seconds} сек':'{hours} h {minutes} min {seconds} sec','{minutes} мин {seconds} сек':'{minutes} min {seconds} sec','{seconds} сек':'{seconds} sec',
'Не удалось распознать ссылку на YouTube':'Could not recognize the YouTube URL',
'Этот ролик уже в архиве. Повторная загрузка не запускалась.':'This video is already in the archive. No new download was started.',
'Для этого ролика загрузка уже запущена или находится в очереди.':'A download for this video is already running or queued.',
'Очередь заполнена. Дождитесь завершения текущих загрузок.':'The queue is full. Wait for the current downloads to finish.',
'Неизвестное действие.':'Unknown action.','Ролик не найден.':'Video not found.',
'Для этого ролика уже выполняется загрузка.':'A download for this video is already running.',
'Все доступные комментарии уже сохранены. Для проверки новых нажмите «Актуализировать комментарии».':'All available comments are already saved. Use Refresh comments to check for new ones.',
'Загрузка прервана перезапуском приложения.':'The download was interrupted by an application restart.',
'Загрузка комментариев прервана перезапуском приложения.':'The comment download was interrupted by an application restart.',
'Задание отменено: запросы остановлены после ограничения YouTube. Автоматического повтора не будет.':'Job cancelled: requests are paused after a YouTube restriction. There will be no automatic retry.',
'Ожидание своей очереди':'Waiting in the queue','Ожидание разрешённого интервала между запросами':'Waiting for the permitted request interval',
'Получение сведений о ролике':'Fetching video information','Получение сведений и комментариев':'Fetching video information and comments',
'Получение субтитров':'Fetching captions','Выбор языка и получение субтитров':'Selecting the caption language and fetching captions',
'Подготовка комментариев':'Processing comments','Сохранение данных':'Saving data',
'Сохранение транскрипта и комментариев в архив':'Saving the transcript and comments to the archive',
'Получение сведений для загрузки комментариев':'Fetching information for the comment download',
'Подготовка комментариев, поиск повторов':'Processing comments and removing duplicates','Обновление архива комментариев':'Updating the comment archive',
'Открытие списка комментариев':'Opening the comment list',
'Получение комментариев: страница {page}':'Fetching comments: page {page}','Получение ответов: страница {page}':'Fetching replies: page {page}',
'Получено комментариев: {count}':'Comments received: {count}',
'Добавлено новых: {added}. Проверено в этой загрузке: {checked}.':'New entries added: {added}. Checked in this download: {checked}.',
'Все доступные комментарии получены.':'All available comments have been received.',
'Повторный запрос пока не запущен. Подождите ещё {seconds} сек.':'No new request was started. Wait another {seconds} seconds.',
'Запросы остановлены после ограничения YouTube. Повторите вручную не раньше чем через {seconds} сек.':'Requests are paused after a YouTube restriction. Retry manually in at least {seconds} seconds.',
'Страница не найдена':'Page not found','Вернуться в архив':'Back to archive','Ошибка приложения':'Application error',
'Не удалось выполнить запрос. Попробуйте открыть страницу позже.':'Could not complete the request. Try opening the page later.',
}
JS_KEYS = ('Транскрипт пока пуст.','Текст скопирован.',
'Браузер запретил копирование. Текст выделен — нажмите Ctrl+C или выберите «Копировать».',
'Длительность:','Статус обновлён:',
'Не удалось прочитать статус. Обновите страницу вручную. Повторная загрузка не запускалась.')


def language():
    return getattr(g, 'language', 'en') if has_request_context() else 'en'


def t(source, **values):
    result = EN.get(source, source) if language() == 'en' else source
    return result.format(**values) if values else result


PATTERNS = [
    (r'Распознано аудио: (\d+) с', 'Распознано аудио: {seconds} с', ('seconds',)),
    (r'Получение комментариев: страница (\d+)', 'Получение комментариев: страница {page}', ('page',)),
    (r'Получение ответов: страница (\d+)', 'Получение ответов: страница {page}', ('page',)),
    (r'Получено комментариев: (\d+)', 'Получено комментариев: {count}', ('count',)),
    (r'Повторный запрос пока не запущен\. Подождите ещё (\d+) сек\.', 'Повторный запрос пока не запущен. Подождите ещё {seconds} сек.', ('seconds',)),
    (r'Запросы остановлены после ограничения YouTube\. Повторите вручную не раньше чем через (\d+) сек\.', 'Запросы остановлены после ограничения YouTube. Повторите вручную не раньше чем через {seconds} сек.', ('seconds',)),
]


def message(source):
    """Translate stored application messages while preserving external error details."""
    if not source or language() == 'ru':
        return source or ''
    if source in EN:
        return t(source)
    for pattern, template, names in PATTERNS:
        match = re.fullmatch(pattern, source)
        if match:
            return t(template, **dict(zip(names, match.groups())))
    summary = re.fullmatch(r'Добавлено новых: (\d+)\. Проверено в этой загрузке: (\d+)\.( Все доступные комментарии получены\.)?', source)
    if summary:
        result = t('Добавлено новых: {added}. Проверено в этой загрузке: {checked}.',added=summary[1],checked=summary[2])
        return result + (' '+t('Все доступные комментарии получены.') if summary[3] else '')
    head, separator, tail = source.partition(': ')
    if separator and head in EN:
        return t(head) + separator + message(tail)
    return source
