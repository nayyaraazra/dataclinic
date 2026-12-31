window.DataClinicRules = (function () {
  const { fetchJson, showAlert, hideAlert, replaceUrlId, createEl } = window.DataClinic;

  let config = {};
  let pendingDeleteRuleId = null;
  let deleteRuleModal = null;

  function formatParams(params) {
    if (!params || Object.keys(params).length === 0) return '—';
    return Object.entries(params)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`)
      .join(' | ');
  }

  function updateParamVisibility() {
    const ruleType = document.getElementById('ruleType').value;
    document.querySelectorAll('.param-group').forEach((el) => el.classList.add('d-none'));

    if (ruleType === 'numeric_range') {
      document.getElementById('paramNumericRange').classList.remove('d-none');
    } else if (ruleType === 'date_format') {
      document.getElementById('paramDateFormat').classList.remove('d-none');
    } else if (ruleType === 'allowed_values') {
      document.getElementById('paramAllowedValues').classList.remove('d-none');
    }
  }

  function buildParameters() {
    const ruleType = document.getElementById('ruleType').value;
    if (ruleType === 'numeric_range') {
      const params = {};
      const minVal = document.getElementById('paramMin').value.trim();
      const maxVal = document.getElementById('paramMax').value.trim();
      if (minVal !== '') params.min = minVal;
      if (maxVal !== '') params.max = maxVal;
      return params;
    }
    if (ruleType === 'date_format') {
      return { format: document.getElementById('paramDateFmt').value.trim() };
    }
    if (ruleType === 'allowed_values') {
      const raw = document.getElementById('paramValues').value;
      return {
        values: raw.split(',').map((s) => s.trim()).filter((s) => s !== ''),
      };
    }
    return {};
  }

  function renderRules(rules) {
    const tbody = document.getElementById('rulesTableBody');
    const badge = document.getElementById('rulesCountBadge');
    badge.textContent = String(rules.length);
    tbody.innerHTML = '';

    if (rules.length === 0) {
      const tr = createEl('tr');
      const td = createEl('td', { colspan: '5', className: 'text-center text-muted py-4' }, 'No validation rules configured yet.');
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    rules.forEach((rule) => {
      const tr = createEl('tr');

      tr.appendChild(createEl('td', { className: 'fw-medium' }, rule.column_name));
      tr.appendChild(createEl('td', {}, rule.rule_type_label));
      tr.appendChild(createEl('td', { className: 'small text-muted' }, formatParams(rule.parameters)));

      const statusTd = createEl('td');
      statusTd.appendChild(
        createEl(
          'span',
          { className: rule.is_active ? 'badge text-bg-success' : 'badge text-bg-secondary' },
          rule.is_active ? 'Active' : 'Disabled'
        )
      );
      tr.appendChild(statusTd);

      const actionsTd = createEl('td', { className: 'text-end text-nowrap' });
      const toggleBtn = createEl(
        'button',
        { type: 'button', className: 'btn btn-outline-secondary btn-sm me-1' },
        rule.is_active ? 'Disable' : 'Enable'
      );
      toggleBtn.addEventListener('click', () => handleToggle(rule.id));

      const deleteBtn = createEl(
        'button',
        { type: 'button', className: 'btn btn-outline-danger btn-sm' },
        'Delete'
      );
      deleteBtn.addEventListener('click', () => openDeleteModal(rule));

      actionsTd.appendChild(toggleBtn);
      actionsTd.appendChild(deleteBtn);
      tr.appendChild(actionsTd);

      tbody.appendChild(tr);
    });
  }

  async function loadRules() {
    const alertEl = document.getElementById('rulesAlert');
    try {
      const data = await fetchJson(config.rulesUrl);
      renderRules(data.rules || []);
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  async function handleAddRule(event) {
    event.preventDefault();
    const alertEl = document.getElementById('rulesAlert');
    const submitBtn = document.getElementById('addRuleSubmitBtn');
    hideAlert(alertEl);

    const payload = {
      column_name: document.getElementById('ruleColumn').value,
      rule_type: document.getElementById('ruleType').value,
      parameters: buildParameters(),
    };

    submitBtn.disabled = true;
    try {
      await fetchJson(config.rulesUrl, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      showAlert(alertEl, 'Validation rule added.', 'success');
      document.getElementById('paramMin').value = '';
      document.getElementById('paramMax').value = '';
      document.getElementById('paramValues').value = '';
      await loadRules();
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    } finally {
      submitBtn.disabled = false;
    }
  }

  async function handleToggle(ruleId) {
    const alertEl = document.getElementById('rulesAlert');
    hideAlert(alertEl);
    try {
      await fetchJson(replaceUrlId(config.toggleUrlTemplate, ruleId), { method: 'POST' });
      await loadRules();
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  function openDeleteModal(rule) {
    pendingDeleteRuleId = rule.id;
    document.getElementById('deleteRuleDescription').textContent = `${rule.column_name} · ${rule.rule_type_label}`;
    deleteRuleModal.show();
  }

  async function handleDelete(ruleId) {
    const alertEl = document.getElementById('rulesAlert');
    hideAlert(alertEl);
    try {
      await fetchJson(replaceUrlId(config.deleteUrlTemplate, ruleId), { method: 'POST' });
      showAlert(alertEl, 'Rule deleted. Historical issues referencing it are preserved as (deleted rule).', 'info');
      await loadRules();
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  async function handleRunValidation() {
    const alertEl = document.getElementById('rulesAlert');
    const btn = document.getElementById('runValidationBtn');
    const spinner = document.getElementById('runSpinner');
    const banner = document.getElementById('latestRunBanner');

    hideAlert(alertEl);
    btn.disabled = true;
    spinner.classList.remove('d-none');

    try {
      const data = await fetchJson(config.validateUrl, { method: 'POST' });
      const run = data.run;
      const total = run.summary ? run.summary.total_issues : 0;
      const evaluated = run.summary ? run.summary.rules_evaluated : 0;

      banner.innerHTML = '';
      const row = createEl('div', { className: 'd-flex flex-wrap justify-content-between align-items-center gap-2' });
      const text = createEl(
        'div',
        {},
        `Run #${run.id} completed: ${total} issue(s) found across ${evaluated} active rule(s).`
      );
      const link = createEl(
        'a',
        { href: run.detail_url, className: 'btn btn-primary btn-sm' },
        'Inspect Issues'
      );
      row.appendChild(text);
      row.appendChild(link);
      banner.appendChild(row);
      banner.classList.remove('d-none');
      showAlert(alertEl, `Validation run #${run.id} completed.`, 'success');
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    } finally {
      btn.disabled = false;
      spinner.classList.add('d-none');
    }
  }

  function init(cfg) {
    config = cfg;
    deleteRuleModal = new bootstrap.Modal(document.getElementById('deleteRuleModal'));
    document.getElementById('confirmDeleteRuleBtn').addEventListener('click', async () => {
      if (!pendingDeleteRuleId) return;
      const ruleId = pendingDeleteRuleId;
      pendingDeleteRuleId = null;
      deleteRuleModal.hide();
      await handleDelete(ruleId);
    });
    document.getElementById('ruleType').addEventListener('change', updateParamVisibility);
    document.getElementById('addRuleForm').addEventListener('submit', handleAddRule);
    document.getElementById('runValidationBtn').addEventListener('click', handleRunValidation);
    updateParamVisibility();
    loadRules();
  }

  return { init };
})();
