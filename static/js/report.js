window.DataClinicReport = (function () {
  let colChart = null;
  let ruleChart = null;

  function drawBarChart(canvasId, wrapId, emptyId, existingChart, countsMap, label, color) {
    const entries = Object.entries(countsMap || {});
    const wrap = document.getElementById(wrapId);
    const empty = document.getElementById(emptyId);
    const canvas = document.getElementById(canvasId);
    if (!canvas) return existingChart;

    if (existingChart) {
      existingChart.destroy();
    }

    if (entries.length === 0) {
      wrap.style.display = 'none';
      empty.classList.remove('d-none');
      return null;
    }

    empty.classList.add('d-none');
    wrap.style.display = 'block';

    return new Chart(canvas, {
      type: 'bar',
      data: {
        labels: entries.map(([k]) => k),
        datasets: [{
          label,
          data: entries.map(([, v]) => v),
          backgroundColor: color,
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
  }

  async function init(reportUrl) {
    try {
      const data = await window.DataClinic.fetchJson(reportUrl);
      const score = data.score || {};
      colChart = drawBarChart(
        'issuesByColumnChart',
        'colChartWrap',
        'colChartEmpty',
        colChart,
        score.issues_by_column,
        'Issues',
        'rgba(220, 53, 69, 0.72)'
      );
      ruleChart = drawBarChart(
        'issuesByRuleChart',
        'ruleChartWrap',
        'ruleChartEmpty',
        ruleChart,
        score.issues_by_rule_type,
        'Issues',
        'rgba(255, 193, 7, 0.8)'
      );
    } catch (_err) {
      document.getElementById('colChartEmpty').classList.remove('d-none');
      document.getElementById('ruleChartEmpty').classList.remove('d-none');
    }
  }

  return { init };
})();
