(() => {
  const catalog = JSON.parse(document.getElementById('ui-messages').textContent);
  window.uiText = key => catalog[key] || key;
})();
