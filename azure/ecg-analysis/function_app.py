"""Azure Function (Python, v2 programming model): POST /api/analyze-ecg.

Body: {"fs": 200, "samples": [...]} - one ECG recording as the dashboard
server stores it. Reply: the analysis from ecg_analysis.analyze() as JSON.
Called by web/server.js when the "Аналіз ЕКГ" button is pressed; protected
by the function key (?code=... or x-functions-key header).
"""

import json
import logging

import azure.functions as func

from ecg_analysis import analyze

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

MAX_SAMPLES = 30 * 60 * 1000  # 30 min at 1 kHz - far above a 10-min recording at 200 Hz


def _json(status, payload):
    return func.HttpResponse(json.dumps(payload, ensure_ascii=False), status_code=status,
                             mimetype="application/json", charset="utf-8")


@app.route(route="analyze-ecg", methods=["POST"])
def analyze_ecg(req: func.HttpRequest) -> func.HttpResponse:
    try:
        body = req.get_json()
    except ValueError:
        return _json(400, {"error": "тіло запиту має бути JSON"})
    fs = body.get("fs") if isinstance(body, dict) else None
    samples = body.get("samples") if isinstance(body, dict) else None
    if not isinstance(fs, (int, float)) or not isinstance(samples, list):
        return _json(400, {"error": "потрібні поля fs (число) і samples (масив)"})
    if len(samples) > MAX_SAMPLES:
        return _json(413, {"error": "запис завеликий"})
    try:
        result = analyze(samples, fs)
    except Exception as e:  # never return a stack trace to the caller
        logging.exception("ECG analysis failed")
        return _json(500, {"error": f"помилка аналізу: {type(e).__name__}"})
    logging.info("ECG analysed: %.0f s, verdict %s", result.get("duration_s") or 0, result["verdict"]["status"])
    return _json(200, result)
