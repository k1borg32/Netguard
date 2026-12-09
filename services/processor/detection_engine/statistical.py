"""Second detection method (F07, spec 9.2): per-source z-score against the source's own recent history.

For every source the method keeps the features of its last `baseline_window_s / window_s` closed windows (a quiet
window counts as zero). A new window is scored per feature as z = (value - mean) / std:

* volume features (flows, packets, bytes) above the threshold -> `abnormal_traffic`
* only connection-structure features (unique ports / hosts) above it -> `unknown` (anomalous, no known class)

Since week 7 (DQ-02, Docs/TestReport 3.5): volume features are scored as log(1 + value) when `log_volume` is on,
so one large transfer of a quiet workstation is a few standard deviations away instead of hundreds, and a window
only counts as abnormal if its value is also at least `min_increase_ratio` times the mean of the history.

The engine runs this on closed windows only and skips it when a rule already fired for the source in that period.
No score before `min_baseline_windows` windows of history. Anomalous windows are not added to the history, so an
attack does not become the new normal. A source quiet for longer than the whole history starts
over, because comparing with a history of zeros would flag any traffic at all.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from .config import StatisticalCfg
from .rules import Finding
from .windows import SourceWindow

VOLUME = ("flows", "packets", "bytes")
STRUCTURE = ("unique_dst_ports", "unique_dst_ips")
LOG_STD_FLOOR = 0.5  # on the log scale: z = 3 over a steady history needs about 4.5x the usual volume


def window_features(w: SourceWindow) -> dict[str, float]:
    return {
        "flows": w.flows,
        "packets": w.packets,
        "bytes": w.bytes,
        "unique_dst_ports": len(w.dst_ports),
        "unique_dst_ips": len(w.dst_ips),
    }


@dataclass
class Score:
    feature: str
    value: float
    mean: float  # mean of the raw values, for the explanation and the minimum increase
    std: float  # on the scale the z-score is computed on (log for volume features with log_volume)
    z: float
    log: bool = False


class SourceBaseline:
    def __init__(self, maxlen: int):
        self.history: deque[dict[str, float]] = deque(maxlen=maxlen)
        self.last_start: float | None = None
        self.wall = 0.0  # wall-clock time of the last update, for forgetting quiet sources

    def _history_at(self, start: float, size_s: int, keys: dict[str, float]) -> list[dict[str, float]]:
        """History as seen from the window at `start`: quiet windows in between count as zeros."""
        hist = list(self.history)
        if self.last_start is None:
            return hist
        gap = round((start - self.last_start) / size_s) - 1
        if gap >= self.history.maxlen:
            return []
        hist += [dict.fromkeys(keys, 0.0)] * max(0, gap)
        return hist[-self.history.maxlen :]

    def observe(self, start: float, size_s: int, values: dict[str, float]) -> None:
        hist = self._history_at(start, size_s, values)
        self.history.clear()
        self.history.extend(hist)
        self.history.append(values)
        self.last_start = start

    def scores(
        self, values: dict[str, float], start: float, size_s: int, log_volume: bool = False
    ) -> tuple[list[Score], int]:
        hist = self._history_at(start, size_s, values)
        out = []
        for feature, value in values.items():
            raw = [h[feature] for h in hist]
            raw_mean = sum(raw) / len(raw) if raw else 0.0
            log = log_volume and feature in VOLUME
            col = [math.log1p(x) for x in raw] if log else raw
            x = math.log1p(value) if log else value
            mean = sum(col) / len(col) if col else 0.0
            std = math.sqrt(sum((c - mean) ** 2 for c in col) / len(col)) if col else 0.0
            if log:
                std = max(std, LOG_STD_FLOOR)
            else:
                # floor: a perfectly steady history (std 0) must not turn one extra flow into an infinite z;
                # sqrt(mean) is the spread of a count that fluctuates randomly (Poisson)
                std = max(std, math.sqrt(mean), 0.1 * mean, 1.0)
            out.append(Score(feature, value, raw_mean, std, (x - mean) / std, log))
        return out, len(hist)


class ZScoreDetector:
    def __init__(self, cfg: StatisticalCfg):
        self.cfg = cfg
        self.baselines: dict[str, SourceBaseline] = {}

    def evaluate(self, src: str, start: float, w: SourceWindow) -> list[Finding]:
        b = self.baselines.get(src)
        if b is None:
            return []
        values = window_features(w)
        scores, n_hist = b.scores(values, start, self.cfg.window_s, self.cfg.log_volume)
        if n_hist < self.cfg.min_baseline_windows:
            return []
        thr = self.cfg.zscore_threshold
        # a feature counts only if it is above the threshold AND clearly above the usual level
        hits = [s for s in scores if s.z >= thr and s.value >= self.cfg.min_increase_ratio * s.mean]
        volume = max((s for s in hits if s.feature in VOLUME), key=lambda s: s.z, default=None)
        structure = max((s for s in hits if s.feature in STRUCTURE), key=lambda s: s.z, default=None)
        if volume is not None:
            det_type, top = "abnormal_traffic", volume
        elif structure is not None:
            det_type, top = "unknown", structure
        else:
            return []
        features: dict[str, float | int | str | bool] = {f: int(v) for f, v in values.items()}
        features.update(
            feature=top.feature,
            baseline_mean=round(top.mean, 3),
            baseline_std=round(top.std, 3),
            zscore=round(top.z, 3),
            zscore_scale="log" if top.log else "linear",
            increase=round(top.value / top.mean, 3) if top.mean else top.value,
            baseline_windows=n_hist,
        )
        return [
            Finding(
                type=det_type,
                method="statistical",
                src_ip=src,
                dst_ip=next(iter(w.dst_ips)) if len(w.dst_ips) == 1 else None,
                observed=top.z,
                threshold=thr,
                explanation=(
                    f"{src} had {int(top.value)} {top.feature.replace('_', ' ')} in {self.cfg.window_s} s; "
                    f"its last {n_hist} windows averaged {top.mean:.1f}"
                    + (
                        f", z-score of log(1 + value) {top.z:.1f} (threshold {thr})."
                        if top.log
                        else f" (std {top.std:.1f}), z-score {top.z:.1f} (threshold {thr})."
                    )
                ),
                features=features,
            )
        ]

    def learn(self, src: str, start: float, w: SourceWindow, wall_now: float) -> None:
        b = self.baselines.get(src)
        if b is None:
            b = self.baselines[src] = SourceBaseline(self.cfg.history_len)
        b.observe(start, self.cfg.window_s, window_features(w))
        b.wall = wall_now

    def forget_idle(self, wall_before: float) -> None:
        """Drop sources not seen since `wall_before` (wall clock); they would start over anyway."""
        for src in [s for s, b in self.baselines.items() if b.wall < wall_before]:
            del self.baselines[src]
