"""ECG record analysis for the dashboard's "Аналіз ЕКГ" button.

Input: one saved recording from the device (lead I, already band-passed
0.5-40 Hz and 50 Hz-notched on the ESP32, usually 200 samples/s).
Output: a JSON-ready dict - first a quality verdict (is there enough clean
ECG to analyse, or is it mostly noise?), then, if it is usable, heart rate,
RR intervals, heart rate variability, rhythm flags, approximate intervals
and an averaged beat for the dashboard to draw.

Signal processing comes from NeuroKit2 (cleaning, R-peak detection with
artifact correction, signal-quality index, polarity check, wave
delineation). The statistics on top of the detected beats are computed
here so that gaps between clean stretches never count as RR intervals.

This is a teaching project, not a medical device: the thresholds below are
textbook resting-adult values, and a single lead cannot support a diagnosis.
"""

import math

import numpy as np
import neurokit2 as nk

WINDOW_S = 10            # quality is judged per 10-second window
MIN_TOTAL_S = 30         # shorter recordings are not analysed at all
MIN_USABLE_S = 30        # at least this much clean ECG is needed
GOOD_FRACTION = 0.8      # >= 80 % usable windows = "good", otherwise "partial"
HR_MIN, HR_MAX = 30, 220             # plausible beat-to-beat heart rate, bpm
RR_MIN_MS, RR_MAX_MS = 60000 / HR_MAX, 60000 / HR_MIN
BRADY_BPM, TACHY_BPM = 60, 100       # resting adult norms
IRREGULAR_CV = 0.15                  # RR coefficient of variation above this = irregular
MIN_BEAT_CORR = 0.75                 # real QRS complexes look alike; noise "beats" don't
QRS_BEFORE_S, QRS_AFTER_S = 0.08, 0.12
BEAT_BEFORE_S, BEAT_AFTER_S = 0.25, 0.45
MAX_TACHOGRAM_POINTS = 600


def _verdict(status, title, reasons):
    return {"status": status, "title": title, "reasons": reasons}


def _round(x, nd=1):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(float(x), nd)


def _beat_similarity(seg, peaks, fs):
    """Mean correlation of each QRS with the window's median QRS. In real ECG
    the complexes are near-identical (> 0.9); in noise or movement the
    "beats" the detector finds are random shapes."""
    before, after = int(QRS_BEFORE_S * fs), int(QRS_AFTER_S * fs)
    beats = [seg[p - before:p + after] for p in peaks if p - before >= 0 and p + after <= len(seg)]
    if len(beats) < 4:
        return 0.0
    beats = np.vstack(beats)
    template = np.median(beats, axis=0)
    corr = []
    for b in beats:
        if np.std(b) < 1e-9 or np.std(template) < 1e-9:
            corr.append(0.0)
        else:
            corr.append(float(np.corrcoef(b, template)[0, 1]))
    return float(np.mean(corr))


def _window_quality(cleaned, fs):
    """Per-window usability: NeuroKit2's Zhao 2018 quality index, a plausible
    number of beats, and QRS complexes that look alike."""
    win = int(WINDOW_S * fs)
    windows = []
    for start in range(0, len(cleaned) - win + 1, win):
        seg = cleaned[start:start + win]
        entry = {"start_s": round(start / fs, 1), "quality": "Unacceptable", "similarity": 0.0, "usable": False, "why": ""}
        if np.std(seg) < 1e-9:
            entry["why"] = "сигнал відсутній (рівна лінія)"
            windows.append(entry)
            continue
        try:
            q = nk.ecg_quality(seg, sampling_rate=fs, method="zhao2018", approach="fuzzy")
        except Exception:  # too few beats for the index to be computed
            q = "Unacceptable"
        entry["quality"] = str(q)
        try:
            _, info = nk.ecg_peaks(seg, sampling_rate=fs, method="neurokit")
            peaks = np.asarray(info["ECG_R_Peaks"])
        except Exception:
            peaks = np.array([])
        bpm = len(peaks) * 60.0 / WINDOW_S
        sim = _beat_similarity(seg, peaks, fs)
        entry["similarity"] = round(sim, 2)
        if q == "Unacceptable" or sim < MIN_BEAT_CORR:
            entry["why"] = "шум або рух"
        elif not HR_MIN <= bpm <= HR_MAX:
            entry["why"] = f"неправдоподібна кількість ударів ({len(peaks)} за {WINDOW_S} с)"
        else:
            entry["usable"] = True
        windows.append(entry)
    return windows


def _rr_runs(peaks, fs, usable_mask):
    """RR intervals (ms) between consecutive beats that both lie in usable
    windows and give a plausible interval; each unbroken stretch is a run."""
    runs, run = [], []
    for a, b in zip(peaks[:-1], peaks[1:]):
        rr = (b - a) * 1000.0 / fs
        ok = usable_mask[a] and usable_mask[b] and RR_MIN_MS <= rr <= RR_MAX_MS
        if ok:
            run.append((int(b), rr))
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    return runs


def _intervals(cleaned, peaks, fs):
    """Approximate PR / QRS / QT medians from NeuroKit2's DWT delineation.
    QRS is taken between the Q and S peaks: DWT's QRS onset/offset come out
    wide (≈150 ms even on clean simulated ECG). Estimates only - one lead,
    200 samples/s, after the device's 0.5 Hz high-pass."""
    try:
        _, waves = nk.ecg_delineate(cleaned, peaks, sampling_rate=fs, method="dwt")
    except Exception:
        return None

    def med(start_key, end_key):
        s = np.asarray(waves.get(start_key, []), dtype=float)
        e = np.asarray(waves.get(end_key, []), dtype=float)
        n = min(len(s), len(e))
        if n == 0:
            return None
        d = (e[:n] - s[:n]) * 1000.0 / fs
        d = d[np.isfinite(d) & (d > 0) & (d < 1000)]
        return float(np.median(d)) if len(d) >= 5 else None

    return {
        "pr_ms": med("ECG_P_Onsets", "ECG_R_Onsets"),
        "qrs_ms": med("ECG_Q_Peaks", "ECG_S_Peaks"),
        "qt_ms": med("ECG_R_Onsets", "ECG_T_Offsets"),
    }


def _average_beat(cleaned, peaks, fs, usable_mask):
    before, after = int(BEAT_BEFORE_S * fs), int(BEAT_AFTER_S * fs)
    beats = [cleaned[p - before:p + after] for p in peaks
             if p - before >= 0 and p + after <= len(cleaned) and usable_mask[p]]
    if len(beats) < 5:
        return None
    med = np.median(np.vstack(beats), axis=0)
    return {"fs": fs, "offset_s": -BEAT_BEFORE_S, "samples": [round(float(v), 2) for v in med]}


def analyze(samples, fs):
    fs = float(fs)
    sig = np.asarray(samples, dtype=float)
    duration = len(sig) / fs if fs > 0 else 0.0
    result = {"library": f"NeuroKit2 {nk.__version__}", "fs": fs, "duration_s": _round(duration)}

    if not 50 <= fs <= 2000 or len(sig) == 0:
        result["verdict"] = _verdict("unusable", "Запис непридатний", ["некоректна частота дискретизації або порожній запис"])
        return result
    if duration < MIN_TOTAL_S:
        result["verdict"] = _verdict("unusable", "Запис закороткий",
                                     [f"запис триває {duration:.0f} с, для аналізу потрібно щонайменше {MIN_TOTAL_S} с"])
        return result

    cleaned = nk.ecg_clean(sig, sampling_rate=fs, method="neurokit")
    # Lead I can be mostly negative (vertical heart axis): detect, and flip
    # only for beat detection - the QRS direction itself is reported.
    try:
        flipped, inverted = nk.ecg_invert(cleaned, sampling_rate=fs)
    except Exception:
        flipped, inverted = cleaned, False
    work = np.asarray(flipped, dtype=float)

    windows = _window_quality(work, fs)
    win = int(WINDOW_S * fs)
    usable_mask = np.zeros(len(work), dtype=bool)
    for w in windows:
        if w["usable"]:
            s = int(w["start_s"] * fs)
            usable_mask[s:s + win] = True
    usable_s = sum(WINDOW_S for w in windows if w["usable"])
    fraction = usable_s / (len(windows) * WINDOW_S) if windows else 0.0
    result["quality"] = {
        "usable_s": usable_s,
        "usable_fraction": _round(fraction, 2),
        "windows": windows,
    }

    if usable_s < MIN_USABLE_S:
        noisy = sum(1 for w in windows if w["why"] == "шум або рух")
        reasons = [f"придатних ділянок лише {usable_s} с із {len(windows) * WINDOW_S} с (потрібно {MIN_USABLE_S} с)"]
        if noisy:
            reasons.append("більшість запису — шум або рух; перевірте контакт електродів і не рухайтеся під час запису")
        result["verdict"] = _verdict("unusable", "Запис непридатний для аналізу", reasons)
        return result

    _, info = nk.ecg_peaks(work, sampling_rate=fs, method="neurokit", correct_artifacts=True)
    peaks = np.asarray(info["ECG_R_Peaks"], dtype=int)
    runs = _rr_runs(peaks, fs, usable_mask)
    rr = np.array([x[1] for run in runs for x in run])
    if len(rr) < 20:
        result["verdict"] = _verdict("unusable", "Запис непридатний для аналізу",
                                     ["у чистих ділянках знайдено замало ударів серця"])
        return result

    succ = np.concatenate([np.diff([x[1] for x in run]) for run in runs if len(run) > 1]) \
        if any(len(run) > 1 for run in runs) else np.array([])
    hr = 60000.0 / rr
    mean_rr = float(np.mean(rr))
    sdnn = float(np.std(rr, ddof=1))
    rmssd = float(np.sqrt(np.mean(succ ** 2))) if len(succ) else None
    pnn50 = float(np.mean(np.abs(succ) > 50) * 100) if len(succ) else None
    cv = sdnn / mean_rr
    mean_hr = 60000.0 / mean_rr

    flags = []
    if mean_hr < BRADY_BPM:
        flags.append({"code": "bradycardia", "text": f"середній пульс {mean_hr:.0f} уд/хв — нижче {BRADY_BPM} (брадикардія у спокої)"})
    elif mean_hr > TACHY_BPM:
        flags.append({"code": "tachycardia", "text": f"середній пульс {mean_hr:.0f} уд/хв — вище {TACHY_BPM} (тахікардія у спокої)"})
    if cv > IRREGULAR_CV:
        flags.append({"code": "irregular", "text": f"ритм нерегулярний: інтервали RR коливаються на {cv * 100:.0f} % (норма до {IRREGULAR_CV * 100:.0f} %)"})
    if inverted:
        flags.append({"code": "inverted_qrs", "text": "QRS у відведенні I переважно від'ємний — можлива вертикальна електрична вісь серця (не помилка запису)"})

    intervals = _intervals(work, peaks[usable_mask[peaks]], fs)
    qtc = None
    if intervals and intervals.get("qt_ms"):
        qtc = intervals["qt_ms"] / math.sqrt(mean_rr / 1000.0)  # Bazett

    status = "ok" if fraction >= GOOD_FRACTION else "partial"
    reasons = [f"придатно {usable_s} с із {len(windows) * WINDOW_S} с запису ({fraction * 100:.0f} %)"]
    if status == "partial":
        reasons.append("аналіз виконано лише за чистими ділянками")
    result["verdict"] = _verdict(status, "Запис придатний для аналізу" if status == "ok" else "Запис частково придатний", reasons)

    tachogram = [{"t_s": round(idx / fs, 2), "rr_ms": round(v, 1)} for run in runs for idx, v in run]
    if len(tachogram) > MAX_TACHOGRAM_POINTS:
        step = len(tachogram) / MAX_TACHOGRAM_POINTS
        tachogram = [tachogram[int(i * step)] for i in range(MAX_TACHOGRAM_POINTS)]

    result.update({
        "beats": int(len(rr) + len(runs)),
        "heart_rate": {"mean": _round(mean_hr), "min": _round(float(np.min(hr))), "max": _round(float(np.max(hr)))},
        "rr_ms": {"mean": _round(mean_rr), "min": _round(float(np.min(rr))), "max": _round(float(np.max(rr)))},
        "hrv": {"sdnn_ms": _round(sdnn), "rmssd_ms": _round(rmssd), "pnn50_pct": _round(pnn50), "rr_cv_pct": _round(cv * 100)},
        "rhythm": {"regular": cv <= IRREGULAR_CV, "qrs_inverted": bool(inverted)},
        "intervals": None if intervals is None else {
            "pr_ms": _round(intervals["pr_ms"], 0), "qrs_ms": _round(intervals["qrs_ms"], 0),
            "qt_ms": _round(intervals["qt_ms"], 0), "qtc_ms": _round(qtc, 0), "approximate": True,
        },
        "flags": flags,
        "average_beat": _average_beat(np.asarray(cleaned, dtype=float), peaks, fs, usable_mask),
        "tachogram": tachogram,
    })
    return result
