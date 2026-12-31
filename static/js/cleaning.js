window.DataClinicClean = (function () {
  const { fetchJson, showAlert, hideAlert, createEl } = window.DataClinic;

  let config = {};
  let queuedOps = [];

  function describeOp(op) {
    if (op.type === 'replace') {
      return `Replace "${op.old_value}" → "${op.new_value}" in "${op.column}"`;
    }
    if (op.type === 'fill') {
      return `Fill missing values in "${op.column}" with "${op.value}"`;
    }
    if (op.type === 'exclude') {
      return `Exclude original row(s): ${op.rows.join(', ')}`;
    }
    if (op.type === 'deduplicate') {
      return op.columns.length > 0
        ? `Remove duplicates by column(s): ${op.columns.join(', ')}`
        : 'Remove duplicate rows (all columns)';
    }
    return op.type;
  }

  function updateOpFields() {
    const type = document.getElementById('opType').value;
    document.querySelectorAll('.op-group').forEach((el) => el.classList.add('d-none'));
    if (type === 'replace') document.getElementById('opFieldsReplace').classList.remove('d-none');
    if (type === 'fill') document.getElementById('opFieldsFill').classList.remove('d-none');
    if (type === 'exclude') document.getElementById('opFieldsExclude').classList.remove('d-none');
    if (type === 'deduplicate') document.getElementById('opFieldsDeduplicate').classList.remove('d-none');
  }

  function renderQueue() {
    const list = document.getElementById('queuedOpsList');
    const previewBtn = document.getElementById('previewCleanBtn');
    const confirmBtn = document.getElementById('confirmCleanBtn');
    list.innerHTML = '';

    previewBtn.disabled = queuedOps.length === 0;
    confirmBtn.disabled = true;
    document.getElementById('exportReadyWrap').classList.add('d-none');

    if (queuedOps.length === 0) {
      list.appendChild(
        createEl('li', { className: 'list-group-item px-0 text-muted small' }, 'No operations queued yet.')
      );
      return;
    }

    queuedOps.forEach((op, idx) => {
      const li = createEl('li', { className: 'list-group-item px-0 d-flex justify-content-between align-items-center gap-2' });
      li.appendChild(createEl('span', { className: 'small' }, describeOp(op)));
      const rmBtn = createEl('button', { type: 'button', className: 'btn btn-outline-danger btn-sm' }, 'Remove');
      rmBtn.addEventListener('click', () => {
        queuedOps.splice(idx, 1);
        renderQueue();
      });
      li.appendChild(rmBtn);
      list.appendChild(li);
    });
  }

  function handleAddOp(event) {
    event.preventDefault();
    const alertEl = document.getElementById('cleanAlert');
    hideAlert(alertEl);

    const type = document.getElementById('opType').value;
    if (type === 'replace') {
      queuedOps.push({
        type: 'replace',
        column: document.getElementById('replaceCol').value,
        old_value: document.getElementById('replaceOld').value,
        new_value: document.getElementById('replaceNew').value,
      });
    } else if (type === 'fill') {
      queuedOps.push({
        type: 'fill',
        column: document.getElementById('fillCol').value,
        value: document.getElementById('fillValue').value,
      });
    } else if (type === 'exclude') {
      const raw = document.getElementById('excludeRows').value;
      const rows = raw.split(',').map((s) => parseInt(s.trim(), 10)).filter((n) => Number.isInteger(n) && n >= 1);
      if (rows.length === 0) {
        showAlert(alertEl, 'Enter at least one valid positive row number (e.g. 2, 5).', 'danger');
        return;
      }
      queuedOps.push({ type: 'exclude', rows });
      document.getElementById('excludeRows').value = '';
    } else if (type === 'deduplicate') {
      const select = document.getElementById('dedupCols');
      const cols = Array.from(select.selectedOptions).map((opt) => opt.value);
      queuedOps.push({ type: 'deduplicate', columns: cols });
    }

    renderQueue();
  }

  function renderPreview(data) {
    document.getElementById('cleanPreviewCard').classList.remove('d-none');
    document.getElementById('prevRowsBefore').textContent = String(data.rows_before);
    document.getElementById('prevRowsAfter').textContent = String(data.rows_after);
    document.getElementById('prevCellsChanged').textContent = String(data.cells_changed);

    const logsEl = document.getElementById('cleanLogsList');
    logsEl.innerHTML = '';
    (data.operation_logs || []).forEach((log) => {
      logsEl.appendChild(createEl('li', {}, log.summary));
    });

    const sampleWrap = document.getElementById('cleanSampleWrap');
    const sampleBody = document.getElementById('cleanSampleBody');
    sampleBody.innerHTML = '';
    const samples = data.sample_changes || [];
    if (samples.length > 0) {
      sampleWrap.classList.remove('d-none');
      samples.forEach((s) => {
        const tr = createEl('tr');
        tr.appendChild(createEl('td', {}, String(s.row_number)));
        tr.appendChild(createEl('td', {}, s.column));
        tr.appendChild(createEl('td', {}, s.operation));
        tr.appendChild(createEl('td', {}, s.before));
        tr.appendChild(createEl('td', {}, s.after));
        sampleBody.appendChild(tr);
      });
    } else {
      sampleWrap.classList.add('d-none');
    }
  }

  async function runClean(mode) {
    const alertEl = document.getElementById('cleanAlert');
    const spinner = document.getElementById('cleanSpinner');
    const previewBtn = document.getElementById('previewCleanBtn');
    const confirmBtn = document.getElementById('confirmCleanBtn');
    hideAlert(alertEl);

    previewBtn.disabled = true;
    confirmBtn.disabled = true;
    spinner.classList.remove('d-none');

    try {
      const data = await fetchJson(config.cleanUrl, {
        method: 'POST',
        body: JSON.stringify({ mode, operations: queuedOps }),
      });
      renderPreview(data);

      if (mode === 'preview') {
        confirmBtn.disabled = false;
        showAlert(alertEl, 'Preview ready. Review the changes and click Confirm to prepare export.', 'info');
      } else {
        const exportWrap = document.getElementById('exportReadyWrap');
        const link = document.getElementById('cleanedDownloadLink');
        link.setAttribute('href', data.export_url);
        exportWrap.classList.remove('d-none');
        confirmBtn.disabled = false;
        showAlert(alertEl, 'Cleaning confirmed. Your download is ready below.', 'success');
      }
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    } finally {
      previewBtn.disabled = queuedOps.length === 0;
      spinner.classList.add('d-none');
    }
  }

  function init(cfg) {
    config = cfg;
    document.getElementById('opType').addEventListener('change', updateOpFields);
    document.getElementById('addOpForm').addEventListener('submit', handleAddOp);
    document.getElementById('clearOpsBtn').addEventListener('click', () => {
      queuedOps = [];
      document.getElementById('cleanPreviewCard').classList.add('d-none');
      renderQueue();
    });
    document.getElementById('previewCleanBtn').addEventListener('click', () => runClean('preview'));
    document.getElementById('confirmCleanBtn').addEventListener('click', () => runClean('confirm'));

    const resolvedRows = Array.isArray(cfg.resolvedRows) ? cfg.resolvedRows : [];
    const fillFromResolved = () => {
      if (resolvedRows.length === 0) return;
      document.getElementById('opType').value = 'exclude';
      updateOpFields();
      document.getElementById('excludeRows').value = resolvedRows.join(', ');
      showAlert(
        document.getElementById('cleanAlert'),
        `Loaded ${resolvedRows.length} row number(s) from Resolved issues. Click "Queue Operation" to add them.`,
        'info'
      );
    };
    const btnInForm = document.getElementById('excludeResolvedBtn');
    if (btnInForm) btnInForm.addEventListener('click', fillFromResolved);

    const quickBtn = document.getElementById('quickExcludeResolvedBtn');
    if (quickBtn) {
      quickBtn.addEventListener('click', () => {
        if (resolvedRows.length === 0) return;
        document.getElementById('opType').value = 'exclude';
        updateOpFields();
        document.getElementById('excludeRows').value = resolvedRows.join(', ');
        queuedOps.push({ type: 'exclude', rows: resolvedRows.slice() });
        renderQueue();
        showAlert(
          document.getElementById('cleanAlert'),
          `Queued exclusion of ${resolvedRows.length} row(s) from Resolved issues.`,
          'info'
        );
      });
    }

    updateOpFields();
    renderQueue();
  }

  return { init };
})();
