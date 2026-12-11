const TIMEOUT_MS = 120 * 1000;

function isConfigured() {
  return Boolean(process.env.AZURE_ECG_ANALYSIS_URL);
}

async function analyzeEcg(ecg) {
  const headers = { 'Content-Type': 'application/json' };
  if (process.env.AZURE_ECG_ANALYSIS_KEY) headers['x-functions-key'] = process.env.AZURE_ECG_ANALYSIS_KEY;
  let res;
  try {
    res = await fetch(process.env.AZURE_ECG_ANALYSIS_URL, {
      method: 'POST',
      headers,
      body: JSON.stringify({ fs: ecg.fs, samples: ecg.samples }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (e) {
    const why = e.name === 'TimeoutError' ? 'Azure не відповів вчасно' : `немає зв'язку з Azure (${e.message})`;
    return { ok: false, status: 504, error: why };
  }
  let body;
  try { body = await res.json(); } catch { body = null; }
  if (res.status === 401 || res.status === 403) {
    return { ok: false, status: 502, error: 'Azure відхилив запит: перевірте AZURE_ECG_ANALYSIS_KEY' };
  }
  if (!res.ok || !body || !body.verdict) {
    return { ok: false, status: 502, error: (body && body.error) || `Azure повернув код ${res.status}` };
  }
  return { ok: true, result: body };
}

module.exports = { isConfigured, analyzeEcg };
