window.DataClinic = (function () {
  function getCsrfToken() {
    const cookieMatch = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (cookieMatch) {
      return decodeURIComponent(cookieMatch[1]);
    }
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : '';
  }

  async function fetchJson(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = Object.assign({ Accept: 'application/json' }, options.headers || {});
    if (method !== 'GET' && method !== 'HEAD') {
      headers['X-CSRFToken'] = getCsrfToken();
      if (options.body && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json';
      }
    }

    const response = await fetch(url, Object.assign({}, options, { method, headers }));
    let data = null;
    try {
      data = await response.json();
    } catch (_err) {
      data = null;
    }

    if (!response.ok) {
      const message = (data && data.error) ? data.error : `Request failed (HTTP ${response.status}).`;
      const error = new Error(message);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function showAlert(el, message, type = 'danger') {
    if (!el) return;
    el.className = `alert alert-${type}`;
    el.textContent = message;
    el.classList.remove('d-none');
  }

  function hideAlert(el) {
    if (!el) return;
    el.classList.add('d-none');
    el.textContent = '';
  }

  function replaceUrlId(templateUrl, id) {
    return templateUrl.replace('/0/', `/${id}/`);
  }

  function createEl(tag, attrs = {}, text = null) {
    const el = document.createElement(tag);
    Object.entries(attrs).forEach(([key, val]) => {
      if (key === 'className') {
        el.className = val;
      } else if (key === 'dataset' && typeof val === 'object') {
        Object.entries(val).forEach(([dk, dv]) => {
          el.dataset[dk] = dv;
        });
      } else {
        el.setAttribute(key, val);
      }
    });
    if (text !== null && text !== undefined) {
      el.textContent = String(text);
    }
    return el;
  }

  return { getCsrfToken, fetchJson, showAlert, hideAlert, replaceUrlId, createEl };
})();
