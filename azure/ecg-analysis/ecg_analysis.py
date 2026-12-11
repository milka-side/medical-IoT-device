"""ECG analysis: quality check, then 1) rhythm, 2) heart rate variability, 3) amplitude-time analysis
of the averaged complex. NeuroKit2 for signal processing; teaching project, not a diagnosis."""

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


# ---------- 1. Rhythm analysis ----------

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


def _rhythm_analysis(rr_all, nn, p_frac, premature, pauses, mean_hr, hr_min, hr_max, inverted, p_positive):
    cv = float(np.std(rr_all, ddof=1) / np.mean(rr_all))
    succ = np.diff(rr_all)
    nrmssd = float(np.sqrt(np.mean(succ ** 2)) / np.mean(rr_all)) if len(succ) else 0.0
    spread = float(np.percentile(nn, 95) - np.percentile(nn, 5)) if len(nn) >= 10 else None
    n_sv = sum(1 for b in premature if b["kind"] == "supraventricular")
    n_v = len(premature) - n_sv

    features = [
        _feature("ЧСС середня", mean_hr, "уд/хв", "60–100", 60, 100),
        _feature("ЧСС мінімальна / максимальна", None, "уд/хв", None, note=f"{hr_min:.0f} / {hr_max:.0f}"),
        _feature("Зубець P перед QRS", None if p_frac is None else p_frac * 100, "% комплексів", "≥ 80 %", 80, None),
        _feature("Варіація інтервалів RR (CV)", cv * 100, "%", "< 10 % у спокої", None, 10, nd=1),
        _feature("Розмах NN (95-й − 5-й перцентиль)", spread, "мс", "≤ 160 мс", None, 160),
        _feature("Передчасні скорочення", len(premature), "", "0 (поодинокі допустимі)", None, 0,
                 note=f"надшлуночкові {n_sv}, шлуночкові {n_v} (за формою QRS)" if premature else None),
        _feature("Паузи RR > 2 с", pauses, "", "0", None, 0),
    ]
    findings = []
    atrial = p_frac is not None and p_frac >= 0.8      # a P wave before (almost) every QRS
    sinus = atrial and p_positive is not False         # sinus P is positive in lead I
    af_like = not atrial and cv > 0.1 and nrmssd > 0.1
    if sinus:
        name = "Синусова брадикардія" if mean_hr < 60 else "Синусова тахікардія" if mean_hr > 100 else "Синусовий ритм"
        conclusion = f"{name}, ЧСС {mean_hr:.0f} уд/хв"
        if spread is not None and spread > 160:
            findings.append("синусова аритмія (коливання NN > 160 мс; дихальна — варіант норми)")
    elif atrial:
        conclusion = (f"Синусовий ритм не підтверджено: зубець P є перед кожним QRS, але у відведенні I від'ємний "
                      f"(перевірте накладання електродів; можливий ектопічний передсердний ритм), ЧСС {mean_hr:.0f} уд/хв")
    elif af_like:
        conclusion = "Ритм несинусовий: нерегулярні RR без чітких зубців P — підозра на фібриляцію передсердь"
    else:
        conclusion = (f"Синусовий ритм не підтверджено: зубець P виявлено перед "
                      f"{0 if p_frac is None else p_frac * 100:.0f} % комплексів (у відведенні I P буває малим)")
    if premature and not af_like:
        findings.append(f"передчасні скорочення: {len(premature)} (надшлуночкові {n_sv}, шлуночкові {n_v}) — підозра на екстрасистолію")
    if pauses:
        findings.append(f"паузи понад 2 с: {pauses}")
    if inverted:
        findings.append("QRS у відведенні I переважно від'ємний — вертикальна або відхилена вправо електрична вісь")
    return {
        "id": "rhythm", "title": "Аналіз ритму", "non_sinus": bool(af_like),
        "method": "R-зубці та зубці P (NeuroKit2), класифікація ритму за наявністю P, ЧСС і регулярністю RR",
        "features": features, "conclusion": conclusion + ("; " + "; ".join(findings) if findings else ""),
    }


# ---------- 2. Heart rate variability ----------

def _lf_hf(nn_run_ms):
    """LF/HF from one continuous NN run: 4 Hz cubic resampling, Welch PSD, band powers in ms² (Task Force 1996)."""
    from scipy.interpolate import CubicSpline
    from scipy.integrate import trapezoid
    from scipy.signal import welch, detrend
    t = np.cumsum(nn_run_ms) / 1000.0
    if t[-1] - t[0] < 120:
        return None
    grid = np.arange(t[0], t[-1], 0.25)
    x = detrend(CubicSpline(t, nn_run_ms)(grid))
    f, pxx = welch(x, fs=4.0, nperseg=min(len(x), 1024))
    band = lambda lo, hi: float(trapezoid(pxx[(f >= lo) & (f < hi)], f[(f >= lo) & (f < hi)]))
    lf, hf = band(0.04, 0.15), band(0.15, 0.4)
    return {"lf": lf, "hf": hf, "ratio": lf / hf if hf > 0 else None, "seconds": t[-1] - t[0]}


def _hrv_analysis(nn, nn_runs, excluded):
    succ = np.concatenate([np.diff(r) for r in nn_runs if len(r) > 1]) if nn_runs else np.array([])
    mean_nn = float(np.mean(nn))
    sdnn = float(np.std(nn, ddof=1))
    rmssd = float(np.sqrt(np.mean(succ ** 2))) if len(succ) else None
    pnn50 = float(np.mean(np.abs(succ) > 50) * 100) if len(succ) else None
    sd1 = float(np.sqrt(0.5) * np.std(succ, ddof=1)) if len(succ) > 2 else None
    sd2 = float(np.sqrt(max(2 * sdnn ** 2 - sd1 ** 2, 0))) if sd1 is not None else None
    longest = max(nn_runs, key=len) if nn_runs else []
    freq = _lf_hf(np.asarray(longest, dtype=float)) if len(longest) > 20 else None
    total_s = float(np.sum(nn)) / 1000.0

    features = [
        _feature("Середній NN", mean_nn, "мс"),
        _feature("SDNN — загальна варіабельність", sdnn, "мс", "32–93 мс", 32, 93),
        _feature("RMSSD — короткочасна (парасимпатична)", rmssd, "мс", "19–75 мс", 19, 75),
        _feature("pNN50", pnn50, "%", None, nd=1),
        _feature("LF (0,04–0,15 Гц)", None if not freq else freq["lf"], "мс²", "193–1009 мс²", 193, 1009),
        _feature("HF (0,15–0,4 Гц)", None if not freq else freq["hf"], "мс²", "83–3630 мс²", 83, 3630),
        _feature("LF/HF — симпато-вагальний баланс", None if not freq else freq["ratio"], "", "1,1–11,6", 1.1, 11.6, nd=2),
        _feature("SD1 / SD2 (діаграма Пуанкаре)", None, "мс", None,
                 note=None if sd1 is None else f"{sd1:.0f} / {sd2:.0f}"),
    ]
    low = sdnn < 32 or (rmssd is not None and rmssd < 19)
    high = sdnn > 93 or (rmssd is not None and rmssd > 75)
    conclusion = ("Знижена варіабельність серцевого ритму" if low
                  else "Підвищена варіабельність (можливі артефакти або аритмія)" if high
                  else "Часові показники ВСР у межах референтних значень для короткого запису")
    off = [f["name"].split(" ")[0] for f in features[4:7] if f["status"] in ("low", "high")]
    if off:
        conclusion += "; поза межами норми: " + ", ".join(off)
    notes = [f"за {len(nn)} нормальними інтервалами NN ({total_s / 60:.1f} хв)"]
    if excluded:
        notes.append(f"виключено інтервали біля {excluded} передчасних скорочень")
    if total_s < 300:
        notes.append("стандарт короткого запису — 5 хв; коротший запис оцінюйте обережно")
    if not freq:
        notes.append("частотний аналіз потребує ≥ 2 хв безперервних NN")
    return {
        "id": "hrv", "title": "Аналіз варіабельності серцевого ритму (ВСР)",
        "method": "Часові, частотні (спектр Велча, Task Force 1996) та нелінійні показники за інтервалами NN; норми — Nunan et al., 2010",
        "features": features, "conclusion": conclusion + " (" + "; ".join(notes) + ")",
    }


# ---------- 3. Amplitude-time analysis of the averaged complex ----------

def _qrs_bounds(beat, r, fs):
    """QRS onset/offset on the averaged beat: where the slope falls below 15 % of its maximum around R."""
    d = np.abs(np.gradient(beat))
    w = int(0.12 * fs)
    lo, hi = max(1, r - w), min(len(beat) - 2, r + w)
    thr = 0.15 * d[lo:hi].max()
    on = r
    while on > lo and (d[on] > thr or d[on - 1] > thr):
        on -= 1
    off = r
    while off < hi and (d[off] > thr or d[off + 1] > thr):
        off += 1
    return on, off


def _p_bounds(beat, q_on, r, rr_med_ms, fs):
    """P on the averaged beat: the largest bump before the QRS, measured from the level just before it;
    its bounds are where it falls below 20 % of its height. None unless the bump returns to baseline."""
    a, _ = _pre_window(rr_med_ms, fs)
    lo, hi = max(0, r - a), q_on - int(0.02 * fs)
    if hi - lo < int(0.06 * fs):
        return None, None, None
    seg = beat[lo:hi]
    base = float(np.median(seg[:max(3, int(0.03 * fs))]))
    d = seg - base
    k = int(np.argmax(np.abs(d)))
    h = d[k]
    if abs(h) < 0.05 * abs(beat[r] - base):
        return None, None, None
    on = k
    while on > 0 and abs(d[on]) > 0.2 * abs(h):
        on -= 1
    off = k
    while off < len(d) - 1 and abs(d[off]) > 0.2 * abs(h):
        off += 1
    if on == 0 or off == len(d) - 1:
        return None, None, None  # no clear bump inside the window
    return lo + on, lo + off, lo + k


def _polarity(name, amp, label=None):
    """Wave polarity in lead I against the normal (positive) one."""
    if amp is None:
        return {"name": name, "value": None, "unit": "", "norm": "позитивний", "status": "na", "note": "не виявлено"}
    note = label or ("позитивний" if amp > 0 else "від'ємний")
    return {"name": name, "value": None, "unit": "", "norm": "позитивний",
            "status": "norm" if note == "позитивний" else "abn", "note": note}


def _t_wave(beat, q_off, r, base, fs):
    """T wave of either polarity: largest deviation 80-450 ms after R; its end by the tangent method
    (steepest slope after the peak, extended to the baseline)."""
    lo, hi = q_off + int(0.04 * fs), min(len(beat) - 2, r + int(0.45 * fs))
    if hi - lo < int(0.08 * fs):
        return None, None
    d = beat[lo:hi] - base
    k = lo + int(np.argmax(np.abs(d)))
    amp = beat[k] - base
    if abs(amp) < 0.05 * abs(beat[r] - base):
        return None, None
    slope = np.gradient(beat)
    tail = slope[k:hi]
    if len(tail) < 3:
        return k, None
    j = k + int(np.argmax(-np.sign(amp) * tail))  # steepest return towards the baseline
    if slope[j] == 0:
        return k, None
    end = j + (base - beat[j]) / slope[j]
    return k, (int(round(end)) if k < end < len(beat) else None)


def _complex_analysis(cleaned, peaks_nn, rr_med_ms, fs):
    rr = int(rr_med_ms * fs / 1000.0)
    before, after = int(0.4 * rr), rr - int(0.4 * rr)
    beats = [cleaned[p - before:p + after] for p in peaks_nn if p - before >= 0 and p + after <= len(cleaned)]
    if len(beats) < 10:
        return None, None
    beat = np.median(np.vstack(beats), axis=0)
    q_on, q_off = _qrs_bounds(beat, before, fs)
    base = float(np.median(beat[max(0, q_on - int(0.06 * fs)):q_on])) if q_on > 5 else float(np.median(beat))
    p_on, p_off, p_peak = _p_bounds(beat, q_on, before, rr_med_ms, fs)
    t_peak, t_off = _t_wave(beat, q_off, before, base, fs)
    ms = lambda a, b: None if a is None or b is None else (b - a) * 1000.0 / fs
    qt = ms(q_on, t_off)
    rr_s = rr_med_ms / 1000.0
    qtc_b = qt / math.sqrt(rr_s) if qt else None
    qtc_f = qt / rr_s ** (1 / 3) if qt else None
    seg = beat[q_on:q_off + 1] - base
    r_amp, s_amp = float(seg.max()), float(seg.min())
    p_amp = None if p_peak is None else float(beat[p_peak] - base)
    t_amp = None if t_peak is None else float(beat[t_peak] - base)
    net = r_amp + s_amp
    polarity = ("позитивний" if net > 0.3 * r_amp else "від'ємний" if net < -0.3 * abs(s_amp) else "двофазний")

    features = [
        _feature("Тривалість P", ms(p_on, p_off), "мс", "≤ 120 мс", None, 120),
        _feature("Інтервал PR", ms(p_on, q_on), "мс", "120–200 мс", 120, 200),
        _feature("Тривалість QRS", ms(q_on, q_off), "мс", "60–100 мс (≤ 120)", 60, 120),
        _feature("Інтервал QT", qt, "мс", note="орієнтовно"),
        _feature("QTc за Базеттом", qtc_b, "мс", "340–450 мс (ч), до 460 мс (ж)", 340, 460),
        _feature("QTc за Фрідеріцією", qtc_f, "мс", "340–450 мс", 340, 450),
        _feature("Амплітуди P / R / S / T", None, "од. АЦП", None,
                 note=" / ".join("—" if a is None else (f"{a:.0f}" if abs(r_amp) >= 20 else f"{a:.2f}") for a in (p_amp, r_amp, s_amp, t_amp))),
        _polarity("Зубець P у відведенні I", p_amp),
        _polarity("Зубець T у відведенні I", t_amp),
        _feature("Співвідношення |T|/R", None if t_amp is None or r_amp <= 0 else abs(t_amp) / r_amp, "", None, nd=2),
        _polarity("QRS у відведенні I", net, label=polarity),
        _feature("Сегмент ST", None, "", None, note="не оцінюється: фільтр 0,5 Гц спотворює ST"),
    ]
    devs = [f["name"] for f in features if f["status"] in ("low", "high")]
    conclusion = ("Тривалості зубців та інтервалів у межах норми (орієнтовно)" if not devs
                  else "Відхилення: " + ", ".join(devs) + " (орієнтовно)")
    if t_amp is not None and t_amp < 0:
        conclusion += "; від'ємний зубець T у відведенні I — можливе порушення реполяризації або неправильне накладання електродів (оцінює лікар)"
    if p_amp is not None and p_amp < 0:
        conclusion += "; від'ємний зубець P у відведенні I — перевірте накладання електродів рук"
    markers = {"p_on": p_on, "p_off": p_off, "qrs_on": q_on, "qrs_off": q_off, "t_off": t_off}
    p_positive = None if p_amp is None else p_amp > 0
    analysis = {
        "id": "complex", "title": "Амплітудно-часовий аналіз усередненого кардіокомплексу",
        "method": f"медіана {len(beats)} нормальних комплексів; межі QRS і P — за нахилом і рівнем сигналу, кінець T — методом дотичної",
        "features": features, "conclusion": conclusion + "; амплітуди у відносних одиницях АЦП, одне відведення (I)",
    }
    avg = {"fs": fs, "offset_s": -before / fs, "samples": [round(float(v), 2) for v in beat], "markers": markers}
    analysis["p_positive"] = p_positive
    return analysis, avg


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
    p_frac = _p_wave_fraction(work, np.array([p for p in usable_peaks if p not in prem_idx]), float(np.median(nn)), fs)

    nn_peaks = [p for p in usable_peaks if p not in prem_idx]
    complex_, avg = _complex_analysis(np.asarray(cleaned, dtype=float), nn_peaks, float(np.median(nn)), fs)
    p_positive = complex_.pop("p_positive") if complex_ else None
    rhythm = _rhythm_analysis(rr, nn, p_frac, premature, pauses, mean_hr, float(np.min(hr)), float(np.max(hr)),
                              inverted, p_positive)
    hrv = _hrv_analysis(nn, nn_runs, len(premature))
    if rhythm.get("non_sinus"):
        hrv["conclusion"] = "ВСР не інтерпретується: ритм несинусовий (показники відображають аритмію, а не вегетативну регуляцію)"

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
        "analyses": [a for a in (rhythm, hrv, complex_) if a],
        "average_beat": avg,
        "tachogram": tachogram,
        "premature_beats_s": [round(b["index"] / fs, 2) for b in premature][:200],
    })
    return result
