# Architecture Document - Detection Engine (M2)

> Owner: Kuzma (M2, Anomaly Detection & Algorithms)
> Covers: `services/processor/` (stream processor + `detection_engine/`), `config/detection.yaml`, the
> detection contract (`detection.v1.json`) from the producer side, and which detections become alerts.
> Spec sections 6 (steps 7-9), 8, 9, 18 ("detection algorithms and time windows"); F05-F09, F17, NFR01-NFR04.
> State: final (week 10). Thresholds tuned in week 6, false-alarm fixes week 7, late flows and failover week 8,
> rules vs. z-score comparison week 9; known limitations in section 15.

## 1. Responsibility

The processor consumes normalised flows from `flows.raw`, groups them into 1 s, 10 s and 60 s windows, computes
the window features, runs the four rules and the statistical method, gives every result a type, severity,
confidence and explanation, decides whether it raises an alert, and publishes it to `detections`. It never
reads the database and never reads the ground-truth `label`.

All the logic is in `services/processor/detection_engine/`, a package without broker or database code, so it is
tested directly (`tests/unit/test_detection_engine.py`). `processor.py` only connects it to the broker.

| Module | What |
|---|---|
| `config.py` | loads and checks `detection.yaml`; invalid or missing value -> `ConfigError`, the processor does not start (UT-17) |
| `windows.py` | tumbling windows over flow time, per-key event clock, per-window features |
| `rules.py` | port scan, DoS-like, brute force, abnormal connection pattern |
| `statistical.py` | second method: per-source z-score against the source's own history |
| `scoring.py` | severity from the ratio, confidence |
| `alerting.py` | which detections become alerts (severity threshold, cooldown, escalation) |
| `engine.py` | runs everything per batch and builds the `detection.v1` messages |

## 2. Data flow

```
flows.raw (key = src_ip)
   |  consume a batch (poll_batch)
   v
engine.add(flow)          -> source windows 1/10/60 s (key src_ip) + target windows (key dst_ip, DoS window)
engine.evaluate(now)
   1. close windows whose time is over -> rules + statistical method -> learn history / profiles
   2. evaluate windows that got flows   -> rules (fire as soon as a threshold is crossed)
   3. severity + confidence + explanation -> alert policy -> detection.v1 (+ alert flag)
   |
   v
detections (key = detection_id) -> persister -> detections table (+ alerts table when alert = true)
```

## 3. Time windows (F05)

**Tumbling windows** of 1, 10 and 60 s, aligned to multiples of their size (`[start, start + size)`). Every flow
goes into one window of each size. Tumbling, not sliding: every flow is counted once per size, a detection has
one well-defined window (part of the deterministic `detection_id`), and the cost per flow is constant. A burst that
straddles a boundary is split in two halves and can stay below the threshold in both; test case DQ-06 measures
how often that happens (a scan of up to twice the threshold can be missed), and a hopping 10 s window (every 5 s)
would be the fix; it is not built (section 15).

**Which rule uses which window** (configurable): DoS 10 s (since week 6: 1 s missed a DDoS behind NAT at about 100
connections per second, and the dataset's timestamps are only exact to the minute, so per-second peaks are not
reliable), port scan 10 s, brute force, abnormal connection pattern and the statistical method 60 s (slower
behaviour needs more evidence).

**Flow time, not wall time.** Windows use `ts_start`, so a PCAP replayed today is analysed with its original
timing, the same as live simulator traffic (deployment doc section 8).

**Event clock per key.** A window closes when its key's clock passes `end + grace_s` (5 s). The clock of a key is
the newest `ts_start` seen for it, moved forward by the wall-clock time since its last flow, so the last window of a
source that went quiet still closes. It is one clock per key, not one per processor, because:

- flows of one source arrive in order (one partition), so the source's own clock is reliable;
- during a fast import, different partitions can be minutes apart in flow time. One global clock would close the
  windows of the slower partitions and drop their flows as late.

A flow for a window that has already closed is **late**: counted (`late_flows` in the periodic `engine stats` log
line) and not added to that window, but still added to the longer windows that are still open.

**Grace of 5 s (week 8).** With 1 s the stack dropped 0.3 to 1.3 % of the flows as late during the CIC-IDS2017
imports and 0.3 % at 5,000 flows/s (Docs/TestReport 2.6 and 3.5, risk R14): during an import the flow time runs
hundreds of times faster than the wall clock, so a short pause of the processor or two partitions read a little
apart already close windows. 5 s of flow time covers that. The cost is small: rules still fire as soon as the
threshold is crossed (section 5), only the final evaluation of a window, the statistical method and the learning of
the history and profiles wait 4 s longer. A flow more than 5 s late is still dropped and counted; that is an
accepted limitation, not a silent loss.

## 4. Features (spec 8, F03)

Per source and window: flows (= connections per window), packets, bytes, unique destination ports, unique
destination hosts, connections and packets per destination, attempts per (destination, login port), and new
destinations compared with the source's profile (new-connection rate). Per target and DoS window: connections,
packets, connections per source. Packets/s and bytes/s are the window values divided by the window size.

For the DoS packet check a flow's packets are spread evenly over its duration and only the share inside the window
counts (week 7): a 2-minute download with 500,000 packets is about 40,000 packets in its first 10 s window, not
500,000. The statistical method keeps the whole flow in the window where it starts.

## 5. Rule-based detection (F06, spec 9.1)

Deterministic: a rule fires when `observed >= threshold` in its window. Thresholds are in `detection.yaml`; the
first estimates were replaced in week 6 with values from the threshold sweep on CIC-IDS2017 (DQ-04,
Docs/TestReport 3.4):

| Type | Window | Observed feature | Threshold | Why this value | Source / destination |
|---|---|---|---|---|---|
| `port_scan` | 10 s | distinct destination ports of one source | 100 (unchanged) | precision 1.00 on the Friday scans; 200 has the same recall and 3.9 instead of 5.8 false per hour, but then a 300-port scan split over two windows no longer raises an alert (the e2e tests, `scan-small.csv` and `make load` rely on it) | src / dst if only one host |
| `dos` (one source) | 10 s (was 1 s) | connections **or** packets from one source to one target, whichever is further above its threshold | 500 connections / 200,000 packets | finds the DDoS of the Friday file (F1 0.90 in the sweep), no more false DoS on normal traffic | src / dst |
| `dos` (DDoS-like) | 10 s | same, summed over all sources of one target, at least `ddos_min_sources` (10) sources | same | | null / dst |
| `brute_force` | 60 s | connection attempts from one source to one (host, login port), ports 22, 3389, 21, 23 | 50 (unchanged) | P = R = 1.00 for every value from 10 to 100, no false alarms | src / dst, port in features |
| `suspicious_pattern` | 60 s | hosts the source contacted that are not in its connection profile (hosts contacted in the last 600 s) | 200 (was 50) | 50 new hosts a minute is normal web browsing (23 false per hour); 200 gives none | src / null |

A source that crosses the port scan threshold is not also reported as a DoS from the same source in the same
period (week 7): a fast scan makes hundreds of connections to one host, and it is one attack, a port scan. The
DDoS-like check per target is not affected.

`suspicious_pattern` is the spec's **Abnormal Connection Pattern** ("significant deviation from the baseline
connection profile"). It compares a source with its own profile instead of a global number, so a client that
always talks to the same 20 servers never triggers it, but the same client suddenly reaching 60 new hosts does. It
counts new hosts, not new (host, port) pairs, so a port scan of one host does not also count as this class. The
profile keeps at most 5,000 hosts per source.

**Early firing.** Rules are evaluated on every batch for every window that got new flows, not only when the window
closes. A detection is created as soon as the threshold is crossed, so latency (NFR02, `created_at -
last_ingested_at`) does not include waiting for the window to end (Conventions section 4).

**Escalation.** A scan that keeps going after its first detection gets a higher ratio. The engine sends the
detection again, with the same `detection_id` and the higher severity, each time it reaches a new severity level
(at most four messages per detection, never two at the same level). The persister keeps the highest severity and
the original `created_at` (section 9).

## 6. Second method: z-score (F07, spec 9.2)

**Method.** For every source we keep the features of its last `baseline_window_s / window_s` = 10 closed 60 s
windows (a quiet minute counts as zeros). A closed window is scored per feature as
`z = (value - mean) / std`:

- volume features (flows, packets, bytes) on the log scale, `log(1 + value)`, with a std floor of 0.5 (week 7,
  `log_volume`). Traffic volume is skewed: a workstation moves a few kB most minutes and sometimes megabytes. On
  raw bytes one such download was a z-score of about 200 against a quiet history, and the method made about 200
  false detections per hour on the Monday normal file, most of them HIGH or CRITICAL (DQ-02). On the log scale the
  same download is a few standard deviations, while a real flood (many times more flows) still stands out;
- structure features (unique ports, unique hosts) on the raw count, with a std floor of
  `max(sqrt(mean), 0.1 * mean, 1)`, the natural spread of a random count, so a steady history (std about 0) does
  not turn one extra port into a huge z;
- in both cases a feature only counts if its value is also at least `min_increase_ratio` (2x) the mean of the
  history: "z = 4" from 100 to 140 ports is not worth an operator's time.

| Highest z >= `zscore_threshold` (3.0) in | Type |
|---|---|
| volume: flows, packets, bytes | `abnormal_traffic` (significant deviation from the historical traffic level) |
| only structure: unique ports, unique hosts | `unknown` (anomalous, but matches no known class) |

- No result before `min_baseline_windows` (10) windows of history, so the first 10 minutes of a source only learn.
- A window that scored as anomalous, or in which a rule fired, is **not** added to the history, so an attack
  does not become the new normal.
- A source quiet for longer than the whole history starts over, because a history of zeros would flag any traffic.
- Runs on closed windows only. Latency stays low because for ongoing traffic `last_ingested_at` is close to the
  window end.

**Why z-score per source** (and not Isolation Forest, which `detection.yaml` keeps open as an option): it needs
no training data set and no extra library, it adapts per host, it can be explained in one sentence ("120 flows,
usually 30 +- 6, z = 15"), and it is cheap enough for 5,000 flows/s. The weakness is that it only sees the
features one at a time and needs a warm-up per source.

**Rules first.** If a rule fired for a source in a period that overlaps the statistical window, the statistical
result for that window is dropped: a known class says more than "the source changed", and without this rule a
port scan would also count as a false positive for `abnormal_traffic` in the per-class metrics.

**Comparison with the rules** (spec 9.2, week 9). `statistical.skip_when_rule_fired: false` turns the "rules
first" filter off, so the z-score also scores the windows a rule explained (they are still not learned), and
`tests/quality/compare_methods.py` runs both methods offline on the same labelled files:

```
python tests/quality/compare_methods.py data/flows/cic-friday-portscan.csv data/flows/cic-tuesday-bruteforce.csv     data/flows/cic-friday-ddos.csv --normal data/flows/cic-monday-normal.csv --min-flows 10
```

Per file and method it reports the episodes the method noticed at all (any class: the z-score can't name one), its
detections on attacks and false ones, the median time from the episode start to its first detection, and the
false detections per hour on the normal file. The table of the final run is in the test report (section 3). What
the two methods are, independent of the numbers:

| | Rules | Z-score per source |
|---|---|---|
| Needs | a threshold per class | 10 minutes of history of the source |
| Names the class | yes (4 classes) | no: `abnormal_traffic` (volume) or `unknown` (structure) |
| New attacker, never seen before | found at once | invisible for 10 minutes (warm-up) |
| Attack below a fixed threshold (5-port scan, slow scan) | missed | found if it differs from the source's own history (DQ-06) |
| Large normal transfers, busy clients | silent unless a threshold is crossed | the main source of false alarms (DQ-02), reduced by the log scale in week 7 |
| Explanation | observed vs. threshold | value vs. the source's mean and z-score |
| Cost | a few counters per window | 10 x 5 numbers per source |

So the methods cover each other: the rules carry the four known classes, the z-score is the safety net for a known
host that starts behaving differently. That is why the rules win where both fire.

## 7. Severity and confidence (F08, spec 9.3)

`ratio = observed / threshold` (`z / zscore_threshold` for the statistical method), so 1.0 = just crossed.
Severity = the highest level in `detection.yaml` whose value is `<= ratio`:

| LOW | MEDIUM | HIGH | CRITICAL |
|---|---|---|---|
| >= 1.0 | >= 1.5 | >= 3.0 | >= 5.0 |

Confidence is how sure we are of the class, not how bad the event is: `min(ceiling, base + 0.1 * ratio)` with
(base, ceiling) = (0.5, 1.0) for rules, (0.4, 0.9) for `abnormal_traffic` and (0.3, 0.7) for `unknown`. A rule
checks the exact behaviour of its class, a z-score only says that a source changed, and `unknown` has no class at
all. The confidence parameters were not tuned: the CIC-IDS2017 files have too few episodes per class to
calibrate them, so they order the methods, they are not probabilities (section 15).

## 8. Explainability (F09)

Every detection carries the evidence an operator needs without opening the raw flows:

- `features`: the observed key values, the `threshold`, the `ratio` and, for the z-score, `baseline_mean`,
  `baseline_std`, `zscore`, `zscore_scale` (`log` or `linear`), `increase` (value / mean), `baseline_windows` and
  which `feature` triggered;
- `window` (size, start, end), `src_ip` / `dst_ip`;
- `explanation`, one sentence with the same numbers, e.g. *"10.66.6.6 contacted 300 distinct destination ports
  on 1 host(s) in 10 s (threshold 100). 3.0x the threshold -> HIGH."*;
- `trace_ids`: up to 20 trace IDs of contributing flows (F15), to follow a detection back to its input.

## 9. Which detections become alerts (F17)

Every detection is stored and visible in the history. An **alert** is the part an operator has to look at and
acknowledge. Raising one for every detection would bury the operator (a 2-minute port scan = 12 detections), and
the spec asks to "reduce false alarms" (section 2). DQ-02 even sets a limit: at most 2 alerts per 10 minutes of
normal traffic, and no HIGH/CRITICAL. The policy is in `detection.yaml`:

```yaml
alerts:
  min_severity: MEDIUM     # LOW = just above the threshold, where most false positives are
  min_severity_by_type:
    unknown: HIGH          # the class with the least evidence behind it
  cooldown_s: 300
```

1. **Severity threshold.** A detection raises an alert only from `min_severity` (MEDIUM, ratio >= 1.5). A LOW
   detection is 1.0-1.5x its threshold: that is where normal traffic peaks are, and where a threshold set a bit too
   low produces noise. Such detections are still stored and counted in the quality metrics. `unknown` needs HIGH
   (z >= 9), because nothing but the deviation supports it.
2. **Cooldown.** At most one alert per (type, source, destination) per 5 minutes of flow time. One attack that
   lasts several windows gives one alert; the alert links to the first detection, and the history shows all of them.
3. **Escalation.** Inside the cooldown, a detection with a **higher** severity than the last alert raises a new
   alert (a scan that turns from MEDIUM into CRITICAL is news). The same detection escalating inside its window
   keeps its single alert.

**Where it runs.** The decision is made in the processor and sent as `alert: true/false` in the detection message
(optional field of `detection.v1`, missing = false). The cooldown needs state per source, and the processor is the
only place where all detections of one source pass through the same instance (flows keyed by src_ip). The
persister writes the alert row (`status = 'NEW'`, `alert_id = uuid5(detection_id)`, `ON CONFLICT (detection_id)
DO NOTHING`) in the same transaction as the detection. So the "Alert & Classification Service" of the spec
reference architecture is split: the policy is in the processor (M2), alert storage and the acknowledge workflow are
in the persister and the API (M3).

Measured on the simulator in week 3 (`normal,port_scan`, 1,000 flows/s, 12 min of flow time): normal traffic 0
detections; one continuous port scan gave 72 detections and 6 alerts, one per cooldown period plus an escalation to
CRITICAL in each. On CIC-IDS2017 normal traffic the policy gave 19.7 alerts per 10 min with the week 5 defaults
(DQ-02); the changes of weeks 6 and 7 target that, the result of the final run is in the test report.

## 10. Contract changes

| Change | Why | Compatible? |
|---|---|---|
| `alert` (optional boolean) in `detection.v1.json` | carries the alert decision to the persister | yes: missing = false, `schema_version` stays 1 |
| same `detection_id` sent again with a higher severity | early firing + escalation | the persister upserts: updates severity, confidence, features, explanation and trace IDs **only** if the new severity is higher; `created_at` and `last_ingested_at` stay from the first detection (#65), so latency is measured to the first detection and an older redelivered message never downgrades a row |

## 11. Scalability and resilience (NFR01, NFR03, NFR04)

- **Throughput.** On the simulator's traffic the engine alone handles about 56,000 flows/s in one process
  (laptop, Python 3.11), more than ten times NFR01. The broker client and JSON decoding cost more than the
  detection; PT-01 measures the whole processor.
- **Several instances.** All source state (windows, history, profile, cooldown) is keyed by src_ip, and flows are
  partitioned by src_ip, so instances never need each other's state.
- **Limitation, DDoS-like check:** target windows only count the sources of the instance's own partitions. With
  one instance the check is exact; with N instances each sees about 1/N of a distributed flood. A fast import
  that keeps the partitions far apart in flow time can also make target-window flows late (the clock of a target
  follows all its sources). The fix, if PT-04/RT-01 show it matters, is a second stage keyed by dst_ip (a
  `flows.by_dst` topic or aggregated partial counts).
- **Restart and failover (week 8, accepted limitation).** Windows, histories and profiles are in memory. When an
  instance is killed (`make scale`, then `make kill-one`), the consumer group gives its partitions to the others
  within about 10 s (README, NFR04) and detection goes on. What is lost, per source of the killed instance:
  - the open windows: a scan that started before the kill and goes on after it is found again by the new owner
    once it crosses the threshold in a new window, so the loss is at most one window (up to 60 s) of evidence;
  - the statistical history: no z-score result for that source for 10 minutes (warm-up, section 6);
  - the connection profile: for 10 minutes every host is new, so `suspicious_pattern` is more sensitive (with the
    threshold of 200 new hosts in 60 s this gave no false detections on normal traffic);
  - the alert cooldown: a running attack can raise one extra alert.

  Offsets are committed before windows close (see `processor.py`), so a crash can also lose the flows of the open
  windows. A state store (or replaying from the offsets where the open windows start) would remove these losses; it
  is not built, because the losses are bounded and short and NFR04 asks for continued processing, which holds.
- **Bad input.** A flow without a needed field is skipped and logged as WARNING; the engine checks the fields before
  changing any window. Late flows are counted.
- **Memory.** Per-source state of sources quiet for longer than it is used (history, profile, cooldown) is removed
  every 60 s.

## 12. Configuration (F16, spec 9.1)

`config/detection.yaml` holds every default. The processor reads it at start (`DETECTION_CONFIG`) and checks it
completely: every key present, types, positive thresholds, every `window_s` one of `windows_s`, `windows_s`
containing 1, 10 and 60, severity levels increasing, `min_baseline_windows` fitting in the baseline, known
types and levels in `alerts`. On any error it logs the field and exits (code 2), so a typo never silently turns a
rule off (UT-17).

**Changing thresholds (week 8 decision).** The API and the settings screen store detection configurations in
`detection_configs` (#48, #77), but the processor does not read them: thresholds take effect by editing
`config/detection.yaml` and restarting the processor:

```
docker compose restart processor
```

A restart costs what a failover costs (section 11: open windows, 10 minutes of statistical warm-up). Runtime
reconfiguration is not in the project specification's functional requirements (F01-F15) and stays a known
limitation (API-07 in the test report). The way to add it later: the API publishes a small control message with the
stored configuration, every processor checks it with the same `parse_config()` and swaps its `DetectionConfig`
between two batches; open windows keep their counts, so the new thresholds apply at once.

## 13. Tests

| Test plan ID | What | Where |
|---|---|---|
| UT-06, UT-13 | window close after size + grace, flows on boundaries, late flows, per-source clock, old PCAP time | `tests/unit/test_pipeline_logic.py`, `test_detection_engine.py` |
| UT-07, UT-08, UT-09 | port scan with evidence, normal traffic silent, same input -> same `detection_id` | `test_pipeline_logic.py` |
| UT-14 | DoS (connections, packets, DDoS-like), brute force, abnormal connection pattern: fire above, silent below; a fast scan is not also a DoS; packets of a long flow spread over its duration | `test_detection_engine.py` |
| UT-15 | z-score: no result before the baseline, abnormal traffic, unknown, rule precedence, restart after silence, log scale against a large transfer, minimum increase, both methods with the rules-first switch off | `test_detection_engine.py` |
| DQ-04 | the shipped thresholds are the ones chosen from the sweep | `test_detection_engine.py` |
| DQ-06 | split scan, scan just below the threshold, slow scan, scan in heavy traffic, busy server and the DDoS-like check | `test_detection_hard_cases.py` |
| DQ-01..04, spec 9.2 | precision / recall per class, threshold sweep, rules vs. z-score, offline on CIC-IDS2017 | `tests/quality/evaluate.py`, `sweep.py`, `compare_methods.py` |
| UT-16 | severity table from the config, confidence range and order | `test_detection_engine.py` |
| UT-17 | invalid / missing config values | `test_detection_engine.py` |
| F17 (unit part of IT-08) | severity threshold, `unknown` needs HIGH, cooldown, escalation, alert flag on escalation, persister alert row and upsert | `test_detection_engine.py`, `test_persister_alerts.py` |
| DQ-07 | labels removed -> same detections | `test_detection_engine.py` |

## 14. Key decisions

| Decision | Alternatives | Why |
|---|---|---|
| Tumbling windows | sliding / hopping windows | one window per flow per size, deterministic detection IDs, constant cost; boundary misses measured in DQ-06 |
| Flow time with a clock per key | wall clock; one watermark per instance | PCAP replay keeps its timing; partitions of a fast import do not make each other late |
| Fire on crossing + escalate | fire when the window closes | NFR02: no waiting for the end of a 60 s window |
| Per-source z-score | Isolation Forest, global z-score | no training set, explainable, per-host baseline, cheap |
| Rules before the statistical method | report both | the per-class metrics would count every rule hit twice; a switch turns it off for the comparison |
| Z-score of log(1 + volume) with a minimum increase (week 7) | raw z-score with a higher threshold | a threshold of 15 on raw values still gave 8 alerts per 10 min on normal traffic (DQ-02); traffic volume is skewed |
| DoS in 10 s windows (week 6) | 1 s with a lower threshold | 150 per second also finds the DDoS but with little margin, and per-second peaks are not reliable in the dataset |
| No runtime reconfiguration, no state store (week 8) | build both | not in F01-F15; losses on restart are bounded (section 11) and the time went into detection quality |
| Alert policy in the processor | in the persister / API | the cooldown needs per-source state, which only the processor has consistently |

## 15. Known limitations (final, week 10)

What the engine does not do, why, and what would fix it. These are also the limitations for the final presentation
(spec 16).

| Limitation | Effect | Possible fix |
|---|---|---|
| A port scan that touches only a few ports (port_scan-003/-004 of the Friday file: 5 ports, again and again) | missed: a rule that counts ports can't tell it from normal traffic, and a threshold low enough gives 277 false scans per hour | a rule on repeated failed connections (flags) per target |
| Tumbling windows | a scan of up to twice the threshold split over two windows is missed (DQ-06) | hopping windows |
| `suspicious_pattern` and `abnormal_traffic` have no labelled episodes in CIC-IDS2017 | their recall can't be measured; every detection of them counts as false | own small labelled captures |
| One DoS episode in the evaluation | DoS recall depends on a single attack | the Wednesday file of CIC-IDS2017 (DoS Hulk, GoldenEye, slowloris); slow DoS like slowloris is probably below every threshold |
| DDoS-like check per instance | with N processors each sees about 1/N of a distributed flood (section 11); a very busy server (200 connections/s from 100 clients) crosses it (DQ-06) | a second stage keyed by destination; per-deployment `ddos_min_sources` |
| State in memory | a restart or failover loses the open windows and 10 minutes of statistical history per source (section 11) | state store |
| Thresholds read at start-up | a change from the settings screen is stored but needs `docker compose restart processor` in `detection.yaml` (section 12) | control message to the processors |
| Flows more than 5 s late (flow time) | dropped and counted in `late_flows` | larger grace, at the cost of later window closing |
| Confidence not calibrated | it orders rule > statistical > unknown, it is not a probability | calibrate on more labelled episodes |
| Escalation inside the cooldown compares with the last alert | a scan around the CRITICAL boundary can alert again when it moves up | compare with the highest severity of the cooldown |
| Z-score warm-up | a new source is invisible to the statistical method for 10 minutes | a shared baseline per subnet as a start value |

## 16. Demo (final presentation)

Stack up (`make up`), dashboard open, then:

1. `make import FILE=data/flows/scan-small.csv`: one port scan of 300 ports in 8 s, a HIGH port scan alert with
   its evidence (ports, threshold, ratio, explanation, trace IDs) in the alert details;
2. with a CIC-IDS2017 file converted as in the dataset section of the architecture document, e.g.
   `make import FILE=data/flows/cic-tuesday-bruteforce.csv`: the FTP and SSH brute force alerts;
3. `make load` and `make scale`, then `make kill-one`: detections keep coming (NFR03, NFR04);
4. the history screen: the LOW detections that did not become alerts, to show the alert policy.
