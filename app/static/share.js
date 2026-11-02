(() => {
  const button = document.getElementById('share-transcript');
  if (!button) return;
  const status = document.getElementById('share-status');
  const dialog = document.getElementById('share-dialog');
  const field = document.getElementById('share-text');
  const copyStatus = document.getElementById('share-copy-status');
  const transcript = () => Array.from(document.querySelectorAll('#transcript .txt'), item => item.textContent.trim()).join(' ');

  function selectText(text) {
    field.value = text;
    if (!dialog.open) dialog.showModal();
    field.focus();
    field.select();
    field.setSelectionRange(0, field.value.length);
  }

  async function copy(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) { /* Provide a user-driven fallback below. */ }
    }
    selectText(text);
    try { return document.execCommand('copy'); } catch (_) { return false; }
  }

  document.getElementById('copy-share-text').addEventListener('click', async () => {
    const success = await copy(field.value);
    copyStatus.textContent = success ? 'Текст скопирован. Вставьте его в нужное приложение.' : 'Автоматическое копирование недоступно. Текст выделен — используйте «Копировать» или Ctrl+C.';
  });

  button.addEventListener('click', async () => {
    const text = transcript();
    if (!text) { status.textContent = 'Транскрипт пока пуст.'; return; }
    button.disabled = true;
    try {
      const payload = {title: button.dataset.title, text};
      if (window.isSecureContext && navigator.share && (!navigator.canShare || navigator.canShare(payload))) {
        try {
          status.textContent = 'Выберите приложение в системном меню отправки.';
          await navigator.share(payload);
          return;
        } catch (error) {
          if (error.name === 'AbortError') { status.textContent = 'Отправка отменена.'; return; }
        }
      }
      const success = await copy(text);
      status.textContent = success ? 'Транскрипт скопирован. Вставьте его в нужное приложение.' : 'Системная отправка недоступна. Скопируйте выделенный текст из открытого окна.';
    } finally {
      button.disabled = false;
    }
  });
})();
