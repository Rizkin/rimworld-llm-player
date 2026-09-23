NEEDLE 3 LATENCY BENCHMARK

Measured requests: 15
Warmup requests: 2
Errors: 0

Steady-state overall (successful needle_wall_ms):

Mean            1229.6 ms
Median          1213.2 ms
P90             1526.0 ms
P95             1557.9 ms
P99             1613.9 ms
Maximum         1627.9 ms

Normal RimWorld observations:

Mean            1531.6 ms
Median          1523.3 ms
P95             1617.5 ms

Large RimWorld observations:

Mean            1165.7 ms
Median          1116.0 ms
P95             1369.0 ms

Prefill:
Median          369.8 tok/s

Decode:
Median          144.7 tok/s

Threshold distribution (successful needle_wall_ms):

bucket | count | percent
--- | --- | ---
<=250 ms | 0 | 0.0
250-500 ms | 0 | 0.0
500-750 ms | 1 | 6.7
750-1000 ms | 1 | 6.7
1-2 sec | 13 | 86.7
2-5 sec | 0 | 0.0
>5 sec | 0 | 0.0

By category (successful needle_wall_ms):

category | n | mean | median | p95
--- | --- | --- | --- | ---
CORPUS_REALISTIC | 3 | 1134.6 | 1101.6 | 1202.0
TOOL_STRESS | 3 | 1372.5 | 1320.4 | 1507.1
NORMAL_RIMWORLD | 3 | 1531.6 | 1523.3 | 1617.5
LARGE_RIMWORLD | 3 | 1165.7 | 1116.0 | 1369.0
SIMPLE | 3 | 943.4 | 1109.5 | 1153.4

Input-size buckets (successful needle_wall_ms):

bucket | n | mean | median | p95
--- | --- | --- | --- | ---
<2K chars | 15 | 1229.6 | 1213.2 | 1557.9
2-5K | 0 | null | null | null
5-10K | 0 | null | null | null
10-20K | 0 | null | null | null
>20K | 0 | null | null | null

Latency over measured order (successful):

requests | n | mean | p95
--- | --- | --- | ---
1-3 | 3 | 1421.4 | 1527.4
4-6 | 3 | 1354.8 | 1597.2
7-9 | 3 | 996.6 | 1397.5
10-12 | 3 | 1214.8 | 1373.2
13-15 | 3 | 1160.2 | 1253.3

Correlations with needle_wall_ms (successful):

pair | pearson r
--- | ---
prompt_chars_vs_needle_wall_ms | 0.5
tool_count_vs_needle_wall_ms | 0.6
tool_schema_chars_vs_needle_wall_ms | 0.6
reasoning_chars_vs_needle_wall_ms | 0.8
function_call_count_vs_needle_wall_ms | -0.1
prefill_tps_vs_needle_wall_ms | -0.3
decode_tps_vs_needle_wall_ms | -0.4

Python stages versus Needle wall (successful):

prompt_build_ms median 0.2 ms
reset_ms median 1.1 ms
response_parse_ms median 0.0 ms
semantic_validation_ms median 0.0 ms
policy_validation_ms median 0.0 ms
planner_total minus needle_wall median 1.5 ms

Adapter comparison (separate from the measured set):

n 15
raw complete median 1144.9 ms
adapter complete median 1100.3 ms
adapter planner_total median 1101.7 ms
adapter overhead median 1.5 ms
adapter overhead 0.14 percent of adapter needle wall

Top slowest requests:

request | category | scenario | chars | tools | wall_ms | prefill | decode | calls | empty | >P95 | >P99
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
5 | NORMAL_RIMWORLD | NORMAL_RIMWORLD-000 | 502 | 93 | 1627.9 | 362.3 | 124.3 | 1 | False | True | True
2 | TOOL_STRESS | TOOL_STRESS-001 | 382 | 93 | 1527.8 | 298.2 | 131.5 | 1 | False | False | False
3 | NORMAL_RIMWORLD | NORMAL_RIMWORLD-001 | 541 | 93 | 1523.3 | 359.5 | 144.2 | 1 | False | False | False
9 | NORMAL_RIMWORLD | NORMAL_RIMWORLD-002 | 499 | 93 | 1443.5 | 375.8 | 146.2 | 1 | False | False | False
10 | LARGE_RIMWORLD | LARGE_RIMWORLD-002 | 483 | 93 | 1397.1 | 369.8 | 150.2 | 1 | False | False | False
4 | TOOL_STRESS | TOOL_STRESS-000 | 332 | 93 | 1320.4 | 384.5 | 137.3 | 0 | True | False | False
13 | TOOL_STRESS | TOOL_STRESS-002 | 325 | 93 | 1269.3 | 369.1 | 146.6 | 0 | True | False | False
1 | CORPUS_REALISTIC | CORPUS_REALISTIC-002 | 156 | 93 | 1213.2 | 357.8 | 128.4 | 2 | False | False | False
11 | SIMPLE | SIMPLE-001 | 207 | 1 | 1158.3 | 374.8 | 141.6 | 2 | False | False | False
6 | LARGE_RIMWORLD | LARGE_RIMWORLD-001 | 488 | 93 | 1116.0 | 311.5 | 139.2 | 1 | False | False | False
14 | SIMPLE | SIMPLE-002 | 194 | 1 | 1109.5 | 373.9 | 145.7 | 1 | False | False | False
15 | CORPUS_REALISTIC | CORPUS_REALISTIC-001 | 162 | 93 | 1101.6 | 392.3 | 145.2 | 1 | False | False | False
12 | CORPUS_REALISTIC | CORPUS_REALISTIC-000 | 164 | 93 | 1089.1 | 376.0 | 149.9 | 1 | False | False | False
7 | LARGE_RIMWORLD | LARGE_RIMWORLD-000 | 495 | 93 | 984.1 | 367.9 | 147.7 | 1 | False | False | False
8 | SIMPLE | SIMPLE-000 | 213 | 2 | 562.4 | 374.4 | 144.7 | 1 | False | False | False

Initialization (excluded from the measured set):

import_ms 11.6
constructor_ms 1346.8
first_inference_ms 848.4

Environment:

timestamp_utc: 2026-09-23T04:00:12.381437+00:00
os: Windows-11-10.0.26200-SP0
cactus_needle: 3.0.4
needle_generation: 3
cpu_model: AMD64 Family 25 Model 68 Stepping 1, AuthenticAMD
logical_cpus: 16
physical_cpus: None
cpu_frequency_mhz: None
ram_total_mb: 16200.140625
ram_available_mb: 2517.078125
process_architecture: 64bit
weights_path: runtime\models\needle3.cact
weights_size: 35335380
weights_sha256: c9d915eca282ed42d1a09b143b592adb4cc6744ffe2d294adf5cfc5548170c38
rimworld_process_running: True

Answers from this run:

1. Needle normally sub-second: no (median 1213.2 ms).
2. Calls >1 second: 13 (86.7 percent of successful calls).
3. Calls >2 seconds: 0 (0.0 percent of successful calls).
4. Calls >5 seconds: 0 (0.0 percent of successful calls).
5. Slowest prompt category by median needle_wall_ms: NORMAL_RIMWORLD (median 1523.3 ms).
6. Larger input materially increases latency: insufficient populated size buckets. Material means the highest populated bucket median is at least 25 percent above the lowest.
7. Full tool-schema prompt materially increases latency: no. TOOL_STRESS median 1320.4 ms versus NORMAL_RIMWORLD median 1523.3 ms. Material means TOOL_STRESS is at least 25 percent slower. TOOL_STRESS embeds the production schema JSON in the commander brief; the agent is still constructed once with the full semantic catalogue.
8. Latency stable over the measured run: yes. First group 1-3 mean 1421.4 ms; last group 13-15 mean 1160.2 ms; ratio 0.8. Stable means the last-group mean stays within 25 percent of the first-group mean.
9. Slow-call stage signal: token counts were absent, so prefill_ms and decode_ms were not derived. Pearson r of prefill_tps versus wall is -0.3; decode_tps versus wall is -0.4. A more negative r means that throughput fell as wall time rose.
10. Python prompt/validation overhead versus Needle wall: median 1.5 ms (0.13 percent of median needle_wall_ms).
