# NetGuard - Test Plan v0.8

Version 0.8, week 10 (2026-12-09), after the detection tuning (#92) and the Playwright scenarios (#86). Owner: Vlad
(M5, Infrastructure, Testing & DevOps).

Changes in v0.8: ST-02, ST-04, ST-05 and SEC-08 automated with Playwright in the CI job `e2e` (#86); DQ-01, DQ-02 and
DQ-04 after the detection tuning of #92, results in the test report, section 7.2.

Changes in v0.7: SEC-03, SEC-05 and SEC-07 pass after token checks on the detection routes and rate limiting (#82);
the xfail marks in `test_security.py` are gone and SEC-07 has two tests (login and per-user limit); IT-06 also checks
the persister log, which has the trace ids of every batch since #82, and sends a token to the API; R5 closed
(persister reconnects, #82); first Playwright test in CI (#81, ST-02).

Changes in v0.6: API and security tests run (API-03 to API-08, SEC-03 to SEC-07, results in the test report,
section 4); `services/api/tests/integration/test_security.py` checks every route at once; IT-06 automated; state of
the components in week 6 (2.1).

Changes in v0.5: first detection quality results, in the test report (section 3); episodes with fewer than 10 flows
left out of recall, macro F1 over the classes with labelled episodes, threshold sweep and content check scripts,
targets reviewed and kept (3.6); new UT-24; status of DQ-01 to DQ-04 and DQ-06 to DQ-08 (12); new risk R15, R14 also
seen during a dataset import.

Changes in v0.4: the simulator is no longer part of the product. Test data comes from prepared PCAP and flow files and
a public labelled dataset (3.6, 5); the load for the performance tests comes from a load generator that is only test
tooling (3.7); simulator test cases removed or moved to the dataset (12); state of the components after week 3 (2.1);
new risks R12 and R13.

Changes in v0.3: state of the components after week 2 (2.1), how the test groups are run (3.1), ground-truth manifest
format (3.6), latency from `last_ingested_at` (3.7, R2), dashboard job in CI (4), first API tests passing (12). How the
system is deployed and how CI works is described in the
[architecture document, deployment section](../ArchitectureDocument/deployment/README.md).

## 1. Introduction

This plan describes what we test in NetGuard, how, where, when and who does it, and when a part counts as done.
It follows section 14 of the project specification and covers the requirements from the
[Vision Document](../VisionDoccument/README.md) (v1.2: F01-F17 without F14, NFR01-NFR11).

Testing is part of development, not a phase at the end. Every feature comes with its tests (definition of done in
[CONVENTIONS](../CONVENTIONS.md)), CI runs them on every pull request, and results go into the test report during the
whole project, not only in week 9.

References:

- Project specification "Network Anomaly Detection Platform - NetGuard" v1.0, mainly sections 4 (functions),
  5 (scenarios), 14 (tests) and 15 (non-functional requirements)
- Vision Document v1.2
- Decision of the supervisors in week 3: the traffic simulator is no longer a requirement
- Team conventions: message contracts, trace IDs, latency, delivery semantics
- Message schemas: `libs/common/src/netguard_common/schemas/`

## 2. Scope

### 2.1 Test items

| Component | Code | Owner | State in week 6 |
|---|---|---|---|
| Load generator (test tooling, not part of the product) | `services/loadgen` | M5 | normal traffic + port scan, used by CI and the performance tests |
| PCAP / flow-file importer | `services/importer` | M1 | CSV and PCAP import (#51), CIC-IDS2017 converter, manifests and replay mode (#63), robustness (#73), small attack test files (#75) |
| Broker + message contracts | Redpanda, `libs/common` | M5 | working |
| Flow processor / detection engine | `services/processor` | M2 | 1/10/60 s windows, four rules, z-score method, severity and alert policy (#62) |
| Persister + database | `services/persister`, `db/` | M3 | writes flows (in batches with `COPY` since #76), detections and alerts; schema by M3 (flows hypertable, detections, alerts, users) |
| REST API | `services/api` | M3 | login (JWT), detections, flows, alerts, dashboard summary and time series, detection configuration (#50) |
| Dashboard | `services/dashboard` | M4 | login, overview with trend charts (#68), alert list and details with acknowledge (#70), history and flows screens (#74); settings screen in review (#77) |
| Deployment and CI | `docker-compose.yml`, `.github/` | M5 | working, dashboard job and build cache added in week 2 |

### 2.2 In scope

All functional requirements F01-F17 (except F14, removed in Vision v1.2) and non-functional requirements
NFR01-NFR11 from Vision v1.2. Section 11 maps
every requirement to test cases.

### 2.3 Out of scope

- live capture from real networks and any traffic leaving the lab machine (spec 16, NFR09)
- attack tools: anomalous traffic only comes from prepared files (a public labelled dataset and captures made
  offline)
- the traffic simulator, removed from the requirements in week 3. Its code is only kept as a load generator for tests
- high availability of the broker and the database (one node each). We test failure of processing instances and
  recovery after a broker/DB restart, not clustering
- full SIEM/IDS functionality and real-world detection rates
- browsers other than current Chrome and Firefox
- usability tests with real operators (only an informal review inside the team in week 7)

## 3. Test approach

### 3.1 Overview

| Type | What it shows | Tools | Where / when | Owner |
|---|---|---|---|---|
| Unit | single functions: parsers, features, windows, rules, statistics, schemas | pytest, pytest-cov | locally + CI on every PR | author of the code |
| Integration | components working together through the real broker and DB | pytest + Docker Compose | CI on every PR | M5 + component owner |
| API | endpoints, contract, errors, authorization | pytest, Schemathesis (week 9) | CI on every PR | M3 + M5 |
| System (end to end) | input -> detection -> dashboard | pytest, Playwright | CI smoke + before demos | M5 + M4 |
| Detection quality | precision, recall, F1, false positives/negatives | evaluation script, labelled datasets | from week 5, final in week 9 | M2 + M5 |
| Performance | throughput, latency, resource usage | load generator (test tooling), measurement script, docker stats, k6 | baseline week 4, campaign week 8 | M5 |
| Resilience | failure and restart of components, recovery | pytest + docker CLI | CI smoke + campaign week 8-9 | M5 |
| Security | input validation, auth, rate limiting, secrets, dependencies | pytest, gitleaks, pip-audit, Trivy, OWASP ZAP | CI + campaign week 9 | M5 + M3 |

`pytest -m "not integration"` runs only the unit tests (no Docker needed). Plain `pytest` also runs the API
integration tests, which start their own disposable DB in Docker. `pytest -m stack` runs the full-stack tests against
the running stack (`make up`). New groups (for example resilience) get their own pytest marker when their first test
is written.

### 3.2 Unit tests

- live in `tests/unit`, no network and no Docker, the whole suite runs in under 30 s
- deterministic: fixed timestamps and seeds, no assertions on the wall clock
- every rule is tested on both sides of its threshold (fires above, stays silent below) and on a window boundary
- coverage is reported in CI. Target: at least 80 % of lines in `libs/common` and in the detection logic by week 6.
  Week 1 baseline: 69 % overall. No coverage target for UI code.

### 3.3 Integration tests

- run against the same compose stack as the demo (one configuration, NFR05)
- every test uses its own fresh source IPs and only checks detections it caused itself. The stack is shared, so the
  order of tests must not matter
- waiting is done by polling with a deadline, never with a fixed sleep
- main chain from spec 14: importer -> broker -> processor -> detector -> database -> API
- contracts: messages are checked against the JSON schemas in `libs/common`. A schema change is a PR with a test
  (CONVENTIONS, section 2)

### 3.4 API tests

For every endpoint: a valid request, invalid parameters (422), missing object (404), no token (401), non-admin on an
administrative operation (403), rate limit (429), and the response matches the OpenAPI schema. The filters from F13
(time, type, severity, source) are checked against data we inserted ourselves. From week 9 Schemathesis generates
requests from the OpenAPI schema and checks that the API never answers with 500.

### 3.5 System tests

Complete scenarios: start the stack with the documented procedure, feed a known input (a prepared PCAP or flow file
with a known attack) and check the alert and its evidence in the API and on the dashboard. The dashboard is
checked with Playwright (headless Chromium) from week 7. Before the mid-term and the final presentation we go through
the demo checklist by hand on a clean clone of the repository.

### 3.6 Detection quality tests

NFR11 asks for precision, recall and F1 per class on a common labelled test set.

**Ground truth.** Every flow of a labelled dataset has a `label`. On top of that every data file comes with a manifest
of attack episodes: class, attacker IP(s), target IP(s), start and end time. For the public dataset the manifest is
generated from its labels by a script and checked by hand on samples; for the small captures we make ourselves it is
written by hand and a second person checks it. Detectors never see the labels: DQ-07 runs the detection with
labels removed and expects exactly the same result.

**Manifest format** (agreed in week 2, issue #6): `libs/common/src/netguard_common/schemas/manifest.v1.json`, checked
by `validate_manifest()` (UT-19). One episode has an ID, the class (one of the five attack classes), attacker and
target IPs or CIDR networks, start and end in flow time (`ts_start`) and optional parameters that describe it. The
manifest is stored next to its data file as `<file>.manifest.json`. Example and rules:
[architecture document, section 8](../ArchitectureDocument/deployment/README.md#8-test-data-and-ground-truth-6).

**Matching detections to episodes.**

- a detection matches an episode when the class is the same, the detection's source (destination for DDoS with many
  sources) belongs to the episode, and the detection window overlaps the episode time (plus/minus one window)
- precision of class c = detections of class c that match an episode of class c / all detections of class c
- recall of class c = episodes of class c matched by at least one detection of class c / all episodes of class c
- F1 = 2PR / (P + R), macro average over the attack classes that have episodes in the test set
- several detections of one episode (for example one per window) count as one match for recall. We also report
  alerts per episode, because too many alerts are a problem for the operator
- a detection with the wrong class counts as a false positive for the predicted class and a false negative for the
  real class (unless another detection got it right). `unknown` detections that hit an episode are reported
  separately as "detected but not classified"
- false alarms: alerts per hour on the normal-only dataset
- episodes with fewer than 10 labelled flows (stray labels of the dataset, for example one flow labelled PortScan
  minutes before the scan) don't count for recall, but a detection that hits them still counts as correct
  (`--min-flows 10`, since week 5)

The matching is implemented in `tests/quality/evaluate.py` (week 4): it reads the manifest next to an imported
labelled file and the detections of the same time range from the database. `tests/quality/sweep.py` (week 5) runs
the engine of the processor directly on a file, without the stack, and scores it the same way; at the default config
it gives the same detections as the stack (test report, 3.1). `tests/quality/check_content.py` checks the content of
every detection (DQ-08) the same way.

We report a table per class, a confusion matrix (real class x predicted class + "missed"), and for every false
positive / false negative of the final run the reason (threshold, window boundary, traffic mix) and what we changed.

**Threshold sweep.** For the main threshold of every rule we measure precision and recall over a range of values (for
example 20-200 unique ports) and the false alarms on the normal-only file, to justify the default in
`config/detection.yaml` (test report, 3.4).

**Targets** (NFR11, reviewed in week 5 after the first measurement and kept: the first run is below them, but nothing
was tuned yet, see the test report, section 3):

- port scan, DoS, brute force (rule based): precision >= 0.90 and recall >= 0.90 on the labelled test set
- macro F1 >= 0.80 over the attack classes with labelled episodes in the test set. CIC-IDS2017 only has port scan,
  DoS and brute force; abnormal traffic and suspicious connection patterns need labelled captures of our own (R15)
- at least 30 min of normal-only traffic: no HIGH/CRITICAL alert and at most 2 alerts per 10 minutes
- small hand-made captures and the held-out part of the dataset: no fixed target, results reported together with
  the error analysis

### 3.7 Performance tests

**Metrics:**

- throughput: flows/s accepted (sent to `flows.raw`), processed and stored
- detection latency (NFR02): from the ingestion of the last flow that contributed to a detection until the detection
  is created, so `created_at - last_ingested_at` (`latency_s` in the `detection_latency` view). Added to the
  detection contract in week 2 (PR #44, risk R2). `created_at - first_ingested_at` is reported as time to detect.
  The processor logs the same value with every detection it sends; the baseline script (`make baseline`) uses that
  log line, because escalated detections had a wrong `latency_s` in the view until #65
- p50 / p95 / p99 / max of the latency
- consumer lag of the processor and persister groups, sampled every 5 s. Lag that keeps growing means the system
  can't keep up
- CPU and memory per container (`docker stats`, every 5 s)
- lost or rejected messages and producer delivery errors (logged as "message not delivered")

**Load levels (NFR01):** 100, 1,000, 5,000 and 10,000 flows/s, then further steps up to 50,000 flows/s or until the
system saturates; we report how far one machine gets. Every level gets 1 min of warm-up (not measured)
and 5 min of measurement. The load generator mixes in 5 % port scan flows from one source, so detections (and
therefore latency values) exist during the run; at 100 flows/s that is below the port scan threshold, so latency is
measured from 1,000 flows/s up. The generator has to reach the requested rate, otherwise the run is invalid. For high rates we run
several generator instances. The load comes from a load generator that is only test tooling: the former simulator
code, kept for this and for the CI pipeline test (M5). Replaying the public dataset at a fixed rate is the alternative
once the importer can replay at a set rate with the timestamps moved to the present (R12).

**Pass criteria:**

- NFR01: 5,000 flows/s for 5 min, the consumer lag does not grow, no messages lost
- NFR02: p95 latency <= 3 s at 5,000 flows/s, without failures
- NFR03: saturation point measured with 1 and with 3 processor instances

**Conditions recorded with every result** (spec 14): CPU, cores, RAM, OS, resources given to Docker, git commit,
configuration (`detection.yaml`, number of instances and partitions), load generator settings and date. The official
campaign runs on one fixed machine (chosen in week 8). We do not compare numbers from different machines.

**API load:** k6 with 50 virtual users that poll the alert list every 2 s, like the dashboard does. We report the p95
response time (informational, there is no NFR for it).

### 3.8 Resilience tests

Spec 15 asks for at least one controlled failure scenario. We plan seven (RT-01 to RT-07). For each one we write down
what we break, how, what should happen, and what we measure: time to recover, missed detections, duplicate alerts,
lost flows.

How we break things:

- `docker kill <container>`: the instance dies and stays down. Docker treats it as a manual stop, so the restart
  policy does not apply (checked in week 1)
- killing the process inside the container: a crash, the restart policy brings the container back
- `docker compose stop` / `start` of the broker or the DB: an outage of the infrastructure

Known limitation: the processor commits offsets before its windows close, so an instance that dies loses its open
windows (at most one window per source). RT-01 and RT-02 count how many detections this costs.

### 3.9 Security tests

From NFR06 and spec 14: input validation, authentication and authorization, rate limiting and basic API/application
vulnerabilities, plus secrets and dependencies. CI already runs gitleaks on every push. pip-audit, a Trivy image scan
and an OWASP ZAP baseline scan are added in week 9.

## 4. Test environment

| Environment | Used for | Setup |
|---|---|---|
| Developer machine | unit tests, quick integration runs | Docker Desktop/Engine with Compose v2, >= 6 GB RAM for Docker, Python 3.12, `docker compose up -d --build` |
| CI | every PR and every push to `main` | GitHub Actions `ubuntu-latest`: lint + unit tests with coverage, gitleaks, dashboard lint/tests/build, API integration tests, integration tests on the full stack |
| Performance machine | performance and resilience campaign | one fixed machine, specs recorded, nothing else running |

- the same compose file and configuration everywhere. Tests use the committed defaults unless a test case says
  otherwise
- everything runs in local Docker networks, ports are bound to 127.0.0.1, no traffic leaves the machine (NFR09)
- image versions are pinned in compose (Redpanda, TimescaleDB, nginx); Python 3.12 in CI and in the containers

## 5. Test data

| ID | Content | Source | Used by | Ready |
|---|---|---|---|---|
| FX | small flow and detection fixtures | written in the tests | unit tests | week 1 (exists) |
| NORMAL | normal traffic only, at least 30 min | benign part of the public labelled dataset (CIC-IDS2017 proposed, issue #52) | false alarms (DQ-02) | week 4 |
| LABELLED | the five attack classes with normal background, a manifest per file; one part for tuning the thresholds, one part held out | public labelled dataset, its attack labels mapped to our five classes | DQ, integration (IT-04) | week 4-5 |
| LOAD | load profiles from 100 flows/s to saturation, about 2 % attacks | load generator (test tooling) | performance | week 4 (baseline), week 8 |
| PCAP-SMALL | small hand-made PCAPs and flow files, also broken ones | written offline (packets go straight into a file, nothing is sent); `data/pcap/sample.pcap` and `data/flows/sample.csv` from PR #51 | importer tests, security, CI | week 3 |
| BAD-INPUT | schema-invalid flows, broken and oversized files, injection strings | written in the tests | security, resilience | week 3 / 9 |

Big files stay outside git (`data/pcap` and the dataset folder are git-ignored) with a checksum list and the download
link in the repository. Load profiles are not stored; they are reproduced from the generator settings.

## 6. Entry and exit criteria

| Level | Entry | Exit |
|---|---|---|
| Unit | code passes lint | all tests pass; coverage target for core modules met (from week 6) |
| Integration / API / system | stack starts with the documented command, all healthchecks green, unit tests pass | all tests pass in CI on `main` |
| Detection quality | detection engine complete for the measured classes, datasets and manifests ready | metrics for all classes, every false positive/negative of the final run explained |
| Performance / resilience campaign (weeks 8-9) | feature freeze for the measured components, system tests pass, performance machine prepared | all planned runs done and recorded with their conditions |
| Final release (week 10) | all of the above | all critical and high test cases pass; NFR01 and NFR02 met, or the gap explained with measurements; no open critical/high defects; test report complete |

**Suspension and resumption.** If the stack does not start from a clean clone or CI on `main` is red, system and
performance testing stops until that is fixed and CI is green again. A performance run is invalid and repeated if the
generator did not reach the requested rate or something else was running on the machine.

## 7. Defect management

- GitHub Issues with the label `bug` and a severity: critical (pipeline stops, data loss, security hole),
  high (wrong detection result, requirement not met), medium, low
- an issue contains steps to reproduce, expected and actual result, commit, trace_id or logs, and the test case ID
- a fixed defect gets a regression test before the issue is closed
- triage at the weekly team meeting

## 8. Roles and responsibilities

| Who | Testing responsibilities |
|---|---|
| Everyone | unit tests for their own code, runs the tests before opening a PR, reviews tests in PRs, takes part in the week 9 campaign (spec 9) |
| M1 - Valeriia (Network Data & Flow Processing) | importer tests, PCAP test files, preparing the labelled dataset and its ground-truth manifests |
| M2 - Kuzma (Anomaly Detection & Algorithms) | unit tests for windows, rules and statistics; detection quality evaluation together with M5; threshold sweeps |
| M3 - Jakub (Data Access and Management API) | API and persistence tests; API security tests (auth, rate limiting) together with M5 |
| M4 - Daniyar (Frontend & Visualization) | dashboard component tests; Playwright end-to-end tests together with M5 |
| M5 - Vlad (Infrastructure, Testing & DevOps) | test plan and report, CI, test environment, load generator, automation of integration/system/performance/resilience/security tests, coordination |

## 9. Schedule

| Week | Test work |
|---|---|
| 1 | test plan v0.1, v0.2 for Vision v1.1; CI with lint, formatting, unit tests + coverage, gitleaks, integration tests; check of the dev environment (section 10) |
| 2 | plan updated with the architecture; detection contract updated to Vision v1.1: `last_ingested_at` and the six classes (R2, R7); ground-truth manifest format with M1 and M2 |
| 3 | importer: unit tests, broken PCAPs (SEC-02), PCAP -> flow integration tests (IT-03, IT-05) |
| 4 | labelled dataset ready with M1 (subset, mapping to our classes, manifests); first performance baseline at 100 / 1,000 / 5,000 flows/s with the load generator (PT-01, PT-02), shown at the mid-term presentation |
| 5 | detection unit tests; evaluation script; first precision/recall/F1 (DQ-01 to DQ-08); targets revisited |
| 6 | API tests including filters, auth and rate limiting (API-01 to API-09, SEC-03 to SEC-07); persistence tests |
| 7 | dashboard end-to-end smoke tests with Playwright (ST-02 to ST-05, SEC-08) |
| 8 | performance campaign (PT-01 to PT-06); resilience scenarios (RT-01 to RT-07) |
| 9 | full regression, final detection quality on the common test set, security scans, test report |
| 10 | re-test of fixes, demo rehearsal on a clean clone (ST-06) |

## 10. Risks

In week 1 we started the skeleton with the documented command and ran the existing tests: 18 unit tests and 2
integration tests passed (2026-10-13, Docker Desktop on Windows 11, 8 CPUs / 8 GB for Docker). While checking the
environment we also scaled the processor, killed an instance and sent invalid data. What we found is part of the
table below. After the week-1 fixes the stack was rebuilt from scratch and the integration tests passed again
(2026-10-14).

| ID | Risk / finding | Impact | What we do |
|---|---|---|---|
| R1 | The Python pipeline may not reach 5,000 flows/s. Full JSON-schema validation alone costs about 0.12 ms per flow (measured), that is about 60 % of one CPU core at 5,000 flows/s. | NFR01 | week 4 baseline: 5,000 flows/s are reached without loss, but the persister and the database (5 indexes per flow row, a checkpoint every minute) fall behind (test report). Week 6: with `COPY` (#76) the persister keeps up at 5,000 flows/s on the laptop (test report 2.6). Still to try if needed: fewer indexes, larger `max_wal_size`; validate everything at the edge (importer, load generator) instead of again in every consumer; scale the processor |
| R2 | Vision v1.1 measures NFR02 from the last flow that contributed to a detection, but the detection contract only has `first_ingested_at`. Measured from the first flow, the latency contains the whole window (>= 10 s for a 10 s window), so 3 s can never pass. | NFR02 can't be measured correctly yet | week 2: `last_ingested_at` in the detection contract, DB column and `detection_latency` view (PR #44). Still open: a rule that fires only when its window closes adds up to one window to the latency, so M2 fires rules as soon as the threshold is crossed |
| R3 | One malformed message on `flows.raw` makes the consumers crash in a loop (processor: missing field -> KeyError; persister: invalid IP -> DB error). The offset is never committed, so they read the same message again after every restart. Reproduced in week 1. | pipeline stops (critical) | importer and load generator validate everything they send (the importer puts rejected records on `flows.deadletter`, PR #51); consumers isolate a failing record (skip it and put it on `flows.deadletter`, which exists but is unused) instead of crashing; RT-06, SEC-01 |
| R4 | Slow failover: after killing one of two processors its partitions waited 44 s (librdkafka default session timeout is 45 s). A crashed persister also blocked its own restart for about 45 s. The CI step "kill one processor" waits only 40 s, so it would fail about half of the time. | NFR04, flaky CI | session timeout lowered to 10 s in `libs/common` (week 1), to be re-measured with RT-01; the persister should close its consumer when it exits (M3) |
| R5 | The persister crashes when the DB connection drops and does not reconnect (seen when the DB container was recreated). | data not stored until the restart | closed: the persister reconnects after a DB connection failure (#82, M3); RT-04 |
| R6 | Windows: compose recreated the DB container when started from `d:\netguard` instead of `D:\netguard` (bind-mount paths are part of the configuration). | unexpected restarts during a demo | documented in the README; `make scale` only touches the processor; later the init files can be built into the image |
| R7 | The message contract still has the old four detection types, Vision v1.1 has the six classes from the spec (Abnormal Traffic and Suspicious Connection Pattern split, Unknown Anomaly added). | per-class quality for the six classes not possible yet | six classes in the contract in week 2 (PR #44), the dashboard already shows both old and new names |
| R8 | Performance numbers depend on the laptop. | results not comparable | one fixed machine, conditions recorded |
| R9 | Flaky integration tests (timing, shared stack). | people start ignoring CI | polling with deadlines, unique data per test, logs uploaded when CI fails |
| R10 | Ground truth for PCAP datasets may be wrong. | wrong precision/recall | manifests generated from the dataset labels and checked by hand on samples; hand-written manifests checked by a second person |
| R11 | Windows/Linux differences (line endings, make, paths). | "works on my machine" | `.gitattributes` (LF), everything runs in Docker, CI on Linux, Windows steps in the README |
| R12 | Replaying a dataset with old timestamps: the processor closes windows by the wall clock, so with a big file every window is closed after each batch and an attack is split into parts below the threshold (found in the week 3 review of the importer). | wrong detection results on the dataset (DQ) | week 4, with M1 and M2: windows by event time in the processor, or the importer moves the timestamps to the present when it replays |
| R13 | The traffic simulator was removed from the requirements in week 3. The controllable load for the performance tests and the input of the CI pipeline test came from it. | NFR01/NFR02 can't be measured without a load source | its code stays only as a load generator in the test tooling (M5), not as a product component |
| R14 | Each window's clock also moves with the wall clock, so flows that reach the processor more than 1 to 2 s late find their window closed and are dropped (found in the week 4 baseline: 4.7 % at 5,000 flows/s). In week 5 also during a dataset import without any stall: 0.3 to 1.3 % of the flows. | detections missed under load, without an error | M2: no closing while the processor is behind; the late-flow counter is part of every performance and detection quality run |
| R15 | The public labelled dataset covers only three of our five attack classes (no abnormal traffic, no suspicious connection pattern) and has a single DDoS episode (found in week 5). | per-class quality (NFR11) can't be measured for two classes; DoS recall depends on one attack | macro F1 over the classes with episodes; the Wednesday file of CIC-IDS2017 for more DoS episodes; small labelled captures of our own for the other two classes (M1, M5) |

Also fixed in week 1: the DB, broker, API and dashboard were published on all network interfaces with a default
password (now 127.0.0.1 only, SEC-11), and there was no `.dockerignore`, so the whole repository including `.venv` and
`.env` was sent to every image build.

## 11. Traceability

| Requirement | Test cases |
|---|---|
| F01 Data ingestion | UT-01, UT-11, IT-03, IT-05, SEC-02, DQ-05 |
| F02 Flow extraction | UT-01, UT-11, IT-03 |
| F03 Feature extraction | UT-12 |
| F04 Stream processing | IT-02, IT-04 |
| F05 Time windows | UT-06, UT-13, DQ-06 |
| F06 Rule-based detection | UT-07, UT-08, UT-14, IT-04, DQ-01, DQ-02, DQ-04, DQ-06 |
| F07 Second detection method | UT-15, IT-04, DQ-01, DQ-02, DQ-03 |
| F08 Classification | UT-02, UT-16, IT-07, DQ-03, DQ-07 |
| F09 Explainability | UT-07, IT-07, DQ-08, ST-02 |
| F10 Database | UT-03, IT-02, IT-05, IT-07, RT-03, RT-07 |
| F11 REST API | IT-01, IT-02, API-01 to API-05, PT-05 |
| F12 Dashboard | ST-02, ST-03, ST-05 |
| F13 Filtering | API-03, ST-04 |
| F14 Simulator | removed in Vision v1.2 |
| F15 Traceability | UT-04, IT-06 |
| F16 Detection configuration | UT-17, API-07, DQ-04 |
| F17 Alert management | IT-08, API-08 |
| NFR01 Performance | UT-05, UT-26, PT-01, PT-02, PT-06, PT-07 |
| NFR02 Latency | PT-03 |
| NFR03 Scalability | PT-04, RT-01 |
| NFR04 Resilience | UT-03, UT-09, UT-10, RT-01 to RT-07 |
| NFR05 Reproducibility | ST-01, ST-06, RT-07 |
| NFR06 Security | UT-01, API-02, API-09, SEC-01 to SEC-12 |
| NFR07 Testability | unit and integration suites in CI, coverage report |
| NFR08 Observability | UT-04, IT-06 |
| NFR09 Data | ST-01 (everything runs locally), test data sources in section 5 |
| NFR10 Documentation | ST-06 |
| NFR11 Detection quality | UT-19, DQ-01, DQ-02, DQ-03, DQ-05 |

## 12. Test cases

Status: **pass** = automated and passing in week 3, **fails** = reproduced problem (see risks), otherwise the week in
which the test is planned. Automated tests carry their ID in the docstring.

### Unit tests (UT)

| ID | Test | Req. | Expected result | Where | Status |
|---|---|---|---|---|---|
| UT-01 | Flow schema: valid flow accepted; wrong types, bad IP, port out of range, unknown or missing field rejected | F01, F02, NFR06 | invalid flows raise `SchemaError` naming the field | `tests/unit/test_messages.py` | pass |
| UT-02 | Detection schema: unknown severity, confidence outside 0-1 and missing `last_ingested_at` rejected; the six classes accepted | F08, NFR02 | `SchemaError` for the invalid ones | `tests/unit/test_messages.py` | pass |
| UT-03 | Deterministic flow and detection IDs | F10, NFR04 | same input -> same ID, so re-imports and redelivery don't duplicate rows | `tests/unit/test_messages.py` | pass |
| UT-04 | Log lines are JSON with service name and trace_id | F15, NFR08 | trace_id set inside `trace_context`, null outside | `tests/unit/test_logging.py` | pass |
| UT-05 | Load generator output matches the flow schema | NFR01 | 500 generated flows are valid | `tests/unit/test_pipeline_logic.py` | pass |
| UT-06 | A window closes only after its size + grace period | F05 | not closed at 10.5 s, closed at 11 s | `tests/unit/test_pipeline_logic.py` | pass |
| UT-07 | Port scan above the threshold | F06, F09 | valid detection with unique ports, threshold and window as evidence | `tests/unit/test_pipeline_logic.py` | pass |
| UT-08 | Normal traffic | F06 | no port scan detection | `tests/unit/test_pipeline_logic.py` | pass |
| UT-09 | Same flows processed twice | NFR04 | same `detection_id` | `tests/unit/test_pipeline_logic.py` | pass |
| UT-10 | Consumer helper gets an undecodable message | NFR04 | message skipped and logged, the rest is processed | `tests/unit/test_broker.py` | pass |
| UT-11 | PCAP parser on a known PCAP | F01, F02 | expected flows (5-tuple, packets, bytes, duration) | `tests/unit/test_pcap_reader.py` | pass |
| UT-12 | Feature extraction per window | F03 | correct connection rate and unique ports/addresses | | week 3-5 |
| UT-13 | 1 s, 10 s and 60 s windows, flows on window boundaries | F05 | each flow counted in the right window | `tests/unit/test_detection_engine.py` | pass |
| UT-14 | DoS, brute force and suspicious connection pattern rules | F06 | fire above the threshold, silent below | `tests/unit/test_detection_engine.py` | pass |
| UT-15 | Statistical method | F07 | baseline built, abnormal traffic detected as a deviation from it, other anomalies reported as `unknown`, no result before the minimum number of baseline windows | `tests/unit/test_detection_engine.py` | pass |
| UT-16 | Severity and confidence | F08 | values follow the ratios in `detection.yaml` | `tests/unit/test_detection_engine.py` | pass |
| UT-17 | Invalid or missing values in `detection.yaml` | F16 | service refuses to start with a clear error | `tests/unit/test_detection_engine.py` | pass |
| UT-18 | Removed in v0.4 (simulator parameters, F14) | - | - | | - |
| UT-19 | Ground-truth manifest: valid manifest accepted; unknown class, empty attackers, end before start, duplicate episode IDs rejected | NFR11 | `SchemaError` naming the problem | `tests/unit/test_manifest.py` | pass |
| UT-20 | CIC-IDS2017 converter: label mapping, 12-hour clock without AM/PM, negative durations skipped, time window | F01, NFR09 | correct flow.v1 rows and class labels | `tests/unit/test_convert_cic.py` | pass |
| UT-21 | Importer replay: timestamps moved to the present, speed and maximum gap respected | F01, NFR05 | rebased timestamps, waits as configured | `tests/unit/test_replay.py` | pass |
| UT-22 | Manifest generator and checker: episodes built from labels, counts compared with the CSV | NFR11 | valid manifest; checker reports OK or FAILED | `tests/unit/test_make_manifest.py`, `tests/unit/test_check_manifest.py` | pass |
| UT-23 | Importer robustness: bad rows rejected with reason, broken file gives clear error and exit code 1 | F01, SEC-02 | summary line always printed | `tests/unit/test_importer_robustness.py` | pass |
| UT-24 | Detection quality matching: same class, attacker or target, window give or take one window; wrong class, `unknown`, several detections per episode, small episodes left out of recall | NFR11 | the rules of section 3.6 | `tests/unit/test_detection_quality.py` | pass |
| UT-25 | Scan test files and slice tool: identical on every run, valid flows, manifest matches the CSV, PCAP gives the same scan, slice with its own manifest | NFR05, NFR11 | all checks hold | `tests/unit/test_scan_fixtures.py` | pass |
| UT-26 | Fast flow check of the importer agrees with the JSON schema: never accepts what the schema rejects, same rejection reason | NFR01, F01 | all checks hold | `tests/unit/test_importer_fast_validation.py` | pass |
| UT-27 | Importer from start to end with a fake broker: topic and key of every message, dead letter, summary line, exit codes, replay, PCAP | F01, F10, F15, SEC-02 | all checks hold | `tests/unit/test_importer_main.py` | pass |

### Integration tests (IT)

| ID | Test | Req. | Expected result | Where | Status |
|---|---|---|---|---|---|
| IT-01 | API health | F11 | `status: ok`, DB reachable | `tests/integration/test_stack.py` | pass |
| IT-02 | Port scan flows sent to the broker | F04, F06, F10, F11 | detection visible in the API within 40 s | `tests/integration/test_stack.py` | pass |
| IT-03 | PCAP import | F01, F02, F10 | flows on the broker and stored with `source = pcap` | `tests/integration/test_import.py` | pass |
| IT-04 | One sample of every attack class from the labelled dataset | F04, F06 | the expected detection type end to end | procedure: [dataset doc, section 10](../ArchitectureDocument/dataset/README.md) | done: 2 of 3 classes detected, re-run after the converter fix in dataset doc 10.6 |
| IT-05 | Same PCAP imported twice | F10, NFR04 | no duplicate flows | `tests/integration/test_import.py` | pass |
| IT-06 | Follow one trace_id | F15, NFR08 | the trace_id of a flow from an imported file is found in the stored flow, in the processor log line of the detection, in the persister log line of the batch, in the stored detection and in the API (details and flows of the detection) | `tests/integration/test_trace_id.py` | pass |
| IT-07 | Stored detection | F08, F09 | type, severity, confidence, time, source, destination, ID, features and window present | | not run as its own test: IT-06 and IT-09 read the stored detection, DQ-08 checks the content of every detection |
| IT-08 | Alert created from a detection | F17 | alert with status `new` in the alert list, linked to its detection | `services/dashboard/e2e/import.e2e.ts` | pass as part of ST-02: the alert of an imported scan is in the list and opens with the explanation of its detection |
| IT-09 | Port scan file (PCAP and flow file, a new attacker address in every run) through the stack | F01, F04, F06, F10 | flows stored with their source; a `port_scan` detection for the attacker within 90 s | `tests/integration/test_e2e_import.py` | pass |

### API tests (API)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| API-01 | Detection list | F11 | contains every field the dashboard uses | pass (`services/api/tests/integration`) |
| API-02 | Invalid query parameters (`limit=0`, `-1`, `501`, `abc`) | NFR06 | 422, never 500 | pass (`services/api/tests/integration`) |
| API-03 | Filters by time, type, severity and source | F13 | only matching rows | pass (`test_list_detections.py`, `test_alerts.py`, `test_flows.py` in `services/api/tests/integration`) |
| API-04 | Flow list and flow details | F11, UC-08 | correct data, 404 for unknown ID | pass (`test_flows.py`) |
| API-05 | Statistics and metrics endpoints | F11 | numbers match the database | pass (`test_dashboard_summary.py`, `test_dashboard_timeseries.py`) |
| API-06 | Removed in v0.4 (simulator control, F14) | - | - | - |
| API-07 | Change a threshold (admin) | F16 | new value used by the detection engine | partly: the API stores and activates the change (`test_detection_configurations.py`), the processor still reads only `detection.yaml` at start-up (F16 at runtime, M2) |
| API-08 | Acknowledge an alert | F17 | status changes and is stored | pass (`test_alerts.py`) |
| API-09 | Schemathesis on the OpenAPI schema | NFR06 | no 500 responses | not run (test report 6.2) |

### System tests (ST)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| ST-01 | Deployment from a clean clone with the documented command | NFR05, NFR09 | all services healthy within 5 min, integration tests pass | automated in CI (first run after push) |
| ST-02 | Flow file with a known attack -> dashboard | F09, F12 | alert shown with its evidence | automated (Playwright, CI job `e2e`): the imported scan is in the alert list and opens with its explanation (`import.e2e.ts`); summary, feature values and contributing flows, then acknowledge (`alert-evidence.e2e.ts`) |
| ST-03 | PCAP import -> dashboard | F01, F12, UC-01 | alerts from the file shown | week 7; input `data/pcap/portscan-small.pcap` |
| ST-04 | History and filters on the dashboard | F13, UC-04, UC-05 | correct rows for each filter | automated (`history-flows.e2e.ts`): History by source, type and severity, a wrong IP explained; Flows by source and destination port, flow details without the label |
| ST-05 | Live statistics and trend charts | F12, UC-06 | values update while traffic runs | automated (`live-overview.e2e.ts`): 120 new flows imported while the Overview is open, the Flows card grows without a reload, charts drawn |
| ST-06 | README procedure done by someone who didn't write it, on a clean machine | NFR05, NFR10 | system runs and demo works without extra help | weeks 4 and 10 (manual) |

### Detection quality (DQ)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| DQ-01 | Precision, recall, F1 per class on LABELLED | F06, F07, F08, NFR11 | NFR11 targets (section 3.6) | fails: macro F1 0.92 after #92 (target met), but port scan recall 0.60; 0.58 in week 5 (test report 3.7 and 7.2) |
| DQ-02 | False alarms on NORMAL | F06, F07, NFR11 | no HIGH/CRITICAL, at most 2 alerts per 10 min | fails: 5.2 alerts per 10 min and 1 HIGH/CRITICAL after #92; 19.7 and 39 in week 5 (test report 7.2) |
| DQ-03 | Confusion matrix including `unknown` | F08, NFR11 | reported, errors analysed | pass in week 5; not repeated after #92 (test report 7.2) |
| DQ-04 | Threshold sweep for every rule | F06, F16 | default thresholds justified by the curves | done in week 5 (`tests/quality/sweep.py`), the 3 defaults changed in #92; after the tuning only at the new defaults (test report 7.2) |
| DQ-05 | Metrics on the held-out part of the dataset (not used for tuning) and on PCAP-SMALL | F01, F06, NFR11 | reported with error analysis | not run (test report 6.2) |
| DQ-06 | Hard cases: scan split across two windows, slow scan just below the threshold, attack hidden in heavy normal traffic | F05, F06 | behaviour documented, misses explained | pass (`tests/unit/test_detection_hard_cases.py`) |
| DQ-07 | Detection with the labels removed | F08 | exactly the same detections | pass (`tests/unit/test_detection_engine.py`) |
| DQ-08 | Content of every detection | F09 | key features, threshold or deviation, window, source/destination, severity and confidence present | pass (`tests/quality/check_content.py`) |

### Performance (PT)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| PT-01 | Load ladder 100 / 1,000 / 5,000 / 10,000 flows/s and up, 1 processor | NFR01 | throughput, lag and resources per level, saturation point found | baseline done in week 4 (test report): stable at 1,000, at 5,000 the lag grows; week 8 |
| PT-02 | 5,000 flows/s for 5 min | NFR01 | lag does not grow, nothing lost | failed on the laptop in week 4 (the persister fell behind, 4.7 % late flows); passes on the laptop in week 6 after `COPY` (#76): nothing lost, lag flat, caught up 2 s after the load, 0.3 % late (test report 2.6); official in week 8 |
| PT-03 | Latency at 5,000 flows/s | NFR02 | p95 <= 3 s (p50, p99, max reported) | pass on the laptop in week 4 (p95 1.24 s), official in week 8 |
| PT-04 | Saturation point with 1 vs 3 processor instances | NFR03 | higher with 3 instances | not run (test report 6.2) |
| PT-05 | API under dashboard-like load (k6, 50 users) | F11 | p95 response time reported | not run (test report 6.2) |
| PT-06 | CPU and memory per container per load level | NFR01 | reported, no container hits its memory limit | baseline in week 4 (test report), week 8 |
| PT-07 | Import of large files: 1,000,000-flow CSV and a 150 MB PCAP, importer alone and into the stack | NFR01, F01 | flows/s and peak memory reported; CSV import faster than 5,000 flows/s, memory does not grow with the file | `tests/performance/import_speed.py` | pass, see dataset doc 11 |

### Resilience (RT)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| RT-01 | Kill 1 of 2 processor instances, then send a port scan to every partition | NFR03, NFR04 | the other instance takes over all partitions; detections for every partition within 40 s | week 8 (manual check in week 1: 44 s before the fix, R4) |
| RT-02 | Processor process crashes inside its container | NFR04 | Docker restarts it and it rejoins the consumer group | not run (test report 6.2) |
| RT-03 | Persister restart under load | F10, NFR04 | no flow lost, no duplicate detections | not run (test report 6.2) |
| RT-04 | DB down for 30 s | NFR04 | API reports `degraded`; persister recovers; data complete afterwards | not run (test report 6.2) |
| RT-05 | Broker down for 30 s | NFR04 | producers and consumers reconnect; nothing lost within the producer timeout | not run (test report 6.2) |
| RT-06 | Malformed message on `flows.raw` | NFR04, NFR06 | consumers skip it (dead-letter topic) and keep working | fails (R3): the processor skips it since week 3, the persister still crashes; re-test week 6 |
| RT-07 | Full restart without wiping volumes | F10, NFR05 | data kept, processing continues | not run (test report 6.2) |

### Security (SEC)

| ID | Test | Req. | Expected result | Status |
|---|---|---|---|---|
| SEC-01 | Schema-invalid flows sent into the pipeline | NFR06 | rejected at the edge, never crash a consumer | partly: the importer and the load generator reject invalid flows (#51), the processor skips them; the persister still stops on one (RT-06) |
| SEC-02 | Broken, oversized and non-PCAP files imported | F01, NFR06 | rejected with an error report, importer keeps running | pass (`tests/integration/test_import.py`) |
| SEC-03 | Request without a token | NFR06 | 401 | pass on all 19 protected routes (`services/api/tests/integration/test_security.py`); the 3 detection routes failed in week 6 and check the token since #82 |
| SEC-04 | Non-admin token on administrative operations (thresholds) | NFR06 | 403 | pass (`test_security.py`, all 4 admin operations, nothing changes) |
| SEC-05 | Tampered or expired JWT | NFR06 | 401 | pass on all protected routes (expired, another user's id, wrong key, `alg: none`, `test_security.py`) |
| SEC-06 | Injection strings in query parameters | NFR06 | 422 or empty result, no 500, no SQL error in the response | pass (`test_security.py`, 10 strings in 19 query parameters) |
| SEC-07 | Too many requests from one client | NFR06 | 429 after the limit | pass: login 10 per minute per address (429 even with the right password), 120 requests per minute per user, both with `Retry-After` (`test_security.py`, limits from #82) |
| SEC-08 | HTML inside detection fields | NFR06 | shown as text on the dashboard, no script runs | automated (`xss.e2e.ts`): HTML in a stored detection (explanation, feature names and values) and in a detection configuration shown as text, no element created, no script ran |
| SEC-09 | Secret scanning | NFR06 | gitleaks on every push finds nothing; `.env` never committed | automated in CI |
| SEC-10 | Dependency audit (pip-audit, npm audit) | NFR06 | no known high/critical vulnerabilities, or documented | pass on 2026-12-08: pip-audit finds nothing, npm audit found react-router 8.5.0 (updated to 8.5.3) |
| SEC-11 | Exposed ports and container users | NFR06 | only 127.0.0.1 ports; containers run as non-root | checked in week 1, automated in week 9 |
| SEC-12 | OWASP ZAP baseline scan of API and dashboard | NFR06 | no high-risk findings | not run (test report 6.2) |

## 13. Reporting

Results go into the test report (`Docs/TestReport`, started with the first performance baseline in week 4). For every
executed test case it contains, as required by spec 14: test case / scenario, expected result, actual result, status
(pass / fail / blocked) and a comment. Performance and resilience runs also include the metrics and the measurement
conditions (section 3.7). CI keeps the JUnit XML and coverage report of every run as artifacts.

Example row:

| ID | Scenario | Expected | Actual | Status | Comment |
|---|---|---|---|---|---|
| RT-01 | kill 1 of 2 processors, port scan on every partition | all detected within 40 s | ... | ... | commit, machine, config |
