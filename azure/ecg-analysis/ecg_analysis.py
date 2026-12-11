"""Preliminary ECG diagnosis: a quality check, then arrhythmia detection (rhythm type, premature beats, pauses).
NeuroKit2 for signal processing; teaching project, not a diagnosis."""

import math

import numpy as np
import neurokit2 as nk

WINDOW_S = 10            # quality is judged per 10-second window
MIN_TOTAL_S = 30         # shorter recordings are not analysed at all
MIN_USABLE_S = 30        # at least this much clean ECG is needed
GOOD_FRACTION = 0.8      # >= 80 % usable windows = "good", otherwise "partial"
HR_MIN, HR_MAX = 30, 220             # plausible beat-to-beat heart rate, bpm
RR_MIN_MS, RR_MAX_MS = 60000 / HR_MAX, 60000 / HR_MIN
MIN_BEAT_CORR = 0.75                 # real QRS complexes look alike; noise "beats" don't
QRS_BEFORE_S, QRS_AFTER_S = 0.08, 0.12
MAX_TACHOGRAM_POINTS = 600


def _verdict(status, title, reasons):
    return {"status": status, "title": title, "reasons": reasons}


def _round(x, nd=1):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(float(x), nd)


def _beat_similarity(seg, peaks, fs):
    """Mean correlation of each QRS with the window's median QRS (real ECG > 0.9, noise is random)."""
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
    """Per-window usability: NeuroKit2 quality index, plausible beat count and look-alike QRS complexes."""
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
    """RR intervals (ms) between consecutive beats in usable windows; each unbroken stretch is a run."""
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


def _feature(name, value, unit, norm=None, lo=None, hi=None, note=None, nd=0):
    """One diagnostic feature: value, reference range and the assessment against it."""
    v = _round(value, nd)
    if v is None:
        status = "info" if note else "na"
    elif lo is not None and v < lo:
        status = "low"
    elif hi is not None and v > hi:
        status = "high"
    elif lo is None and hi is None:
        status = "info"
    else:
        status = "norm"
    return {"name": name, "value": v, "unit": unit, "norm": norm, "status": status, "note": note}


def _qrs_template(sig, peaks, fs):
    before, after = int(QRS_BEFORE_S * fs), int(QRS_AFTER_S * fs)
    beats = [sig[p - before:p + after] for p in peaks if p - before >= 0 and p + after <= len(sig)]
    return np.median(np.vstack(beats), axis=0) if len(beats) >= 5 else None


def _corr(a, b):
    if a is None or b is None or len(a) != len(b) or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def _premature_beats(runs, sig, fs, template):
    """Premature beats: RR < 80 % of the local median, followed by a longer (compensatory) RR.
    A QRS unlike the template (r < 0.8) suggests a ventricular origin, otherwise supraventricular."""
    before, after = int(QRS_BEFORE_S * fs), int(QRS_AFTER_S * fs)
    found = []
    for run in runs:
        rrs = [x[1] for x in run]
        for i in range(3, len(run) - 1):
            ref = float(np.median(rrs[max(0, i - 8):i]))
            if rrs[i] < 0.8 * ref and rrs[i] < 0.85 * rrs[i - 1] and rrs[i + 1] > 1.1 * rrs[i]:
                p = run[i][0]
                shape = sig[p - before:p + after] if p - before >= 0 and p + after <= len(sig) else None
                kind = "ventricular" if _corr(shape, template) < 0.8 else "supraventricular"
                found.append({"index": p, "kind": kind})
    return found


def _pre_window(rr_med_ms, fs):
    """Samples before R where the P wave lies: from 250 ms (or 45 % of RR at fast rates) to 80 ms before R,
    i.e. ending before the QRS onset, which is identical in every beat and would fake a P."""
    return int(min(0.25, 0.45 * rr_med_ms / 1000.0) * fs), int(0.08 * fs)


def _p_wave_fraction(sig, peaks, rr_med_ms, fs):
    """Share of QRS complexes preceded by the patient's own P wave: the averaged pre-QRS segment must
    hold a clear P (> 5 % of R), and each beat's pre-QRS segment must resemble it (r > 0.3)."""
    a, b = _pre_window(rr_med_ms, fs)
    segs = [sig[p - a:p - b] for p in peaks if p - a >= 0]
    if len(segs) < 10:
        return None
    segs = np.vstack(segs)
    segs = segs - np.linspace(segs[:, :1], segs[:, -1:], segs.shape[1], axis=1)[..., 0]  # remove drift
    template = np.median(segs, axis=0)
    r_amp = float(np.median(np.abs(sig[peaks]))) or 1.0
    if np.ptp(template) < 0.05 * r_amp:
        return 0.0
    return float(np.mean([_corr(s_, template) > 0.3 for s_ in segs]))


def _rhythm_analysis(rr_all, nn, p_frac, premature, pauses, mean_hr, hr_min, hr_max):
    cv = float(np.std(rr_all, ddof=1) / np.mean(rr_all))
    succ = np.diff(rr_all)
    nrmssd = float(np.sqrt(np.mean(succ ** 2)) / np.mean(rr_all)) if len(succ) else 0.0
    spread = float(np.percentile(nn, 95) - np.percentile(nn, 5)) if len(nn) >= 10 else None
    n_sv = sum(1 for b in premature if b["kind"] == "supraventricular")
    n_v = len(premature) - n_sv

    features = [
        _feature("ЧСС середня", mean_hr, "уд/хв", "60–100", 60, 100, note=f"мін. {hr_min:.0f}, макс. {hr_max:.0f}"),
        _feature("Зубець P перед QRS", None if p_frac is None else p_frac * 100, "% комплексів", "≥ 80 %", 80, None),
        _feature("Коливання інтервалів RR (95-й − 5-й перцентиль NN)", spread, "мс", "≤ 160 мс", None, 160),
        _feature("Передчасні скорочення (екстрасистоли)", len(premature), "", "0, поодинокі допустимі", None, 0,
                 note=f"надшлуночкові {n_sv}, шлуночкові {n_v}" if premature else None),
        _feature("Паузи RR > 2 с", pauses, "", "0", None, 0),
    ]
    hints = ["скільки разів на хвилину б'ється серце",
             "чи задає ритм природний водій ритму серця (синусовий вузол)",
             "наскільки рівномірно б'ється серце; невеликі коливання з диханням — норма",
             "позачергові удари серця",
             "довгі перерви між ударами"]
    for f, h in zip(features, hints):
        f["hint"] = h

    atrial = p_frac is not None and p_frac >= 0.8      # a P wave before (almost) every QRS
    af_like = not atrial and cv > 0.1 and nrmssd > 0.1
    found, plain, level = [], [], "norm"
    if atrial:
        if mean_hr < 60:
            found.append("синусова брадикардія")
            plain.append("Серце б'ється повільніше за 60 уд/хв. У спокої, уві сні чи в тренованих людей це буває нормою.")
            level = "attention"
        elif mean_hr > 100:
            found.append("синусова тахікардія")
            plain.append("Серце б'ється частіше за 100 уд/хв — так буває при навантаженні, хвилюванні чи температурі.")
            level = "attention"
        else:
            found.append("синусовий ритм")
            plain.append("Ритм задає природний водій ритму серця, частота нормальна.")
        if spread is not None and spread > 160:
            found.append("синусова аритмія")
            plain.append("Частота помітно змінюється з диханням — це звичайне явище, особливо в молодих людей.")
    elif af_like:
        found.append("підозра на фібриляцію передсердь (нерегулярні RR без зубців P)")
        plain.append("Серце б'ється хаотично, без ознак роботи природного водія ритму. Це може бути фібриляція "
                     "передсердь — покажіть запис лікарю.")
        level = "alert"
    else:
        found.append("ритм не визначено: зубці P чітко не виявлено")
        plain.append("За цим записом не вдалося впевнено визначити, звідки йде ритм. Спробуйте записати ще раз у спокої.")
        level = "attention"
    if premature and not af_like:
        found.append(f"екстрасистолія — передчасних скорочень: {len(premature)} (надшлуночкові {n_sv}, шлуночкові {n_v})")
        plain.append(f"Помічено позачергових ударів: {len(premature)}. Поодинокі бувають і в здорових людей; "
                     "якщо їх багато — варто показати запис лікарю.")
        level = "alert" if level == "alert" else "attention"
    if pauses:
        found.append(f"паузи RR > 2 с: {pauses}")
        plain.append(f"Були паузи між ударами довші за 2 секунди ({pauses}) — покажіть запис лікарю.")
        level = "alert"
    if level == "norm":
        plain.append("Небезпечних порушень ритму не виявлено.")

    found[0] += f", ЧСС {mean_hr:.0f} уд/хв"
    conclusion = "; ".join(found)
    return {
        "id": "rhythm", "title": "Детекція аритмій",
        "method": "R-зубці — NeuroKit2; зубці P — за усередненим шаблоном ділянки перед QRS. Критерії: синусовий ритм — "
                  "P перед ≥ 80 % QRS; брадикардія < 60, тахікардія > 100 уд/хв; синусова аритмія — коливання NN "
                  "> 160 мс; фібриляція передсердь — немає P, CV RR > 10 % і нормований RMSSD > 10 %; екстрасистола — "
                  "RR < 80 % локальної медіани з компенсаторною паузою, шлуночкова — форма QRS відрізняється "
                  "(кореляція з шаблоном < 0,8); пауза — RR > 2 с.",
        "features": features,
        "conclusion": conclusion[0].upper() + conclusion[1:],
        "explanation": " ".join(plain),
        "level": level,
    }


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
    # Lead I can be mostly negative (vertical heart axis): flip it for beat detection.
    try:
        flipped, _ = nk.ecg_invert(cleaned, sampling_rate=fs)
    except Exception:
        flipped = cleaned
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

    template = _qrs_template(work, peaks[usable_mask[peaks]], fs)
    premature = _premature_beats(runs, work, fs, template)
    prem_idx = {b["index"] for b in premature}
    # NN = normal-to-normal: drop the intervals into and out of each premature beat.
    nn_runs, cur = [], []
    for run in runs:
        for k, (idx, v) in enumerate(run):
            prev = run[k - 1][0] if k else None  # interval = prev beat -> this beat
            if idx in prem_idx or (prev is not None and prev in prem_idx):
                if len(cur) > 1:
                    nn_runs.append(cur)
                cur = []
            else:
                cur.append(v)
        if len(cur) > 1:
            nn_runs.append(cur)
        cur = []
    nn = np.array([v for r in nn_runs for v in r]) if nn_runs else rr
    hr = 60000.0 / rr
    mean_hr = 60000.0 / float(np.mean(nn))
    pauses = int(np.sum(rr > 2000))
    usable_peaks = peaks[usable_mask[peaks]]
    p_frac = _p_wave_fraction(work, np.array([p for p in usable_peaks if p not in prem_idx]),
                                          float(np.median(nn)), fs)
    rhythm = _rhythm_analysis(rr, nn, p_frac, premature, pauses, mean_hr, float(np.min(hr)), float(np.max(hr)))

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
        "analyses": [rhythm],
        "tachogram": tachogram,
        "premature_beats_s": [round(b["index"] / fs, 2) for b in premature][:200],
    })
    return result
