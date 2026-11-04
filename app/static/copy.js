(() => {
  const t = window.uiText || (value => value);
  const button = document.getElementById('copy-transcript');
  if (!button) return;
  const status = document.getElementById('copy-status');

  function legacyCopy(text) {
    const field = document.createElement('textarea');
    field.value = text;
    field.readOnly = true;
    field.style.position = 'fixed';
    field.style.left = '-9999px';
    document.body.appendChild(field);
    try {
      field.select();
      field.setSelectionRange(0, text.length);
      return document.execCommand('copy');
    } catch (_) {
      return false;
    } finally {
      field.remove();
      button.focus();
    }
  }

  button.addEventListener('click', async () => {
    if (button.disabled) return;
    const text = Array.from(document.querySelectorAll('#transcript .txt'), item => item.textContent.trim()).join(' ');
    if (!text) { status.textContent = t('Транскрипт пока пуст.'); return; }
    button.disabled = true;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        try { await navigator.clipboard.writeText(text); copied = true; } catch (_) { /* Try browser fallback. */ }
      }
      if (!copied) copied = legacyCopy(text);
      if (copied) {
        status.textContent = t('Текст скопирован.');
      } else {
        const range = document.createRange();
        range.selectNodeContents(document.getElementById('transcript'));
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        status.textContent = t('Браузер запретил копирование. Текст выделен — нажмите Ctrl+C или выберите «Копировать».');
      }
    } finally {
      button.disabled = false;
    }
  });
})();
