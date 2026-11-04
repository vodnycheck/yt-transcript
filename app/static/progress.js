(() => {
  const t = window.uiText || (value => value);
  let running = true;
  window.addEventListener('pagehide', () => { running = false; });
  for (const panel of document.querySelectorAll('[data-job-url][data-active="true"]')) {
    const setText = (selector, value) => {
      const node = panel.querySelector(selector);
      if (node && node.textContent !== value) node.textContent = value;
    };
    async function poll() {
      if (!running) return;
      try {
        const response = await fetch(panel.dataset.jobUrl, {cache:'no-store'});
        if (!response.ok) throw new Error('status');
        const state = await response.json();
        if (!running) return;
        panel.dataset.stage = state.stage;
        setText('.job-stage', state.stage_label);
        setText('.job-detail', state.detail);
        setText('.job-timing', [state.elapsed ? t('Длительность:') + ' ' + state.elapsed : '', state.updated_label ? t('Статус обновлён:') + ' ' + state.updated_label : ''].filter(Boolean).join(' · '));
        if (!state.busy) { running = false; window.location.reload(); return; }
        setTimeout(poll, 3000);
      } catch (_) {
        setText('.job-connection', t('Не удалось прочитать статус. Обновите страницу вручную. Повторная загрузка не запускалась.'));
      }
    }
    setTimeout(poll, 1500);
  }
})();
