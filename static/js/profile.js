window.DataClinicProfile = (function () {
  const MAX_CHART_COLUMNS = 20;
  let missingChart = null;

  async function init(profileUrl) {
    const loadingEl = document.getElementById('profileChartLoading');
    const errorEl = document.getElementById('profileChartError');
    const emptyEl = document.getElementById('profileChartEmpty');
    const wrapEl = document.getElementById('profileChartWrap');
    const noteEl = document.getElementById('profileChartNote');
    const canvas = document.getElementById('missingValuesChart');

    if (!canvas) return;

    try {
      const data = await window.DataClinic.fetchJson(profileUrl);
      const cols = Array.isArray(data.columns) ? data.columns.slice() : [];

      loadingEl.classList.add('d-none');
      if (cols.length === 0) {
        emptyEl.classList.remove('d-none');
        return;
      }

      let displayCols = cols;
      if (cols.length > MAX_CHART_COLUMNS) {
        displayCols = cols
          .sort((a, b) => b.missing_count - a.missing_count)
          .slice(0, MAX_CHART_COLUMNS);
        noteEl.textContent = `Showing top ${MAX_CHART_COLUMNS} of ${cols.length} columns by missing count`;
      }

      const labels = displayCols.map((c) => c.name);
      const counts = displayCols.map((c) => c.missing_count);

      if (missingChart) {
        missingChart.destroy();
        missingChart = null;
      }

      wrapEl.style.display = 'block';
      missingChart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels,
          datasets: [{
            label: 'Missing Values',
            data: counts,
            backgroundColor: 'rgba(13, 110, 253, 0.72)',
            borderColor: 'rgba(13, 110, 253, 1)',
            borderWidth: 1,
            borderRadius: 4,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
          },
          scales: {
            y: {
              beginAtZero: true,
              ticks: { precision: 0 },
            },
          },
        },
      });
    } catch (err) {
      loadingEl.classList.add('d-none');
      window.DataClinic.showAlert(errorEl, err.message, 'danger');
    }
  }

  return { init };
})();
