NEEDLE 3 LATENCY BENCHMARK

Measured requests: 500
Warmup requests: 20
Errors: 0

Steady-state overall (successful needle_wall_ms):

Mean            2620.0 ms
Median          2341.9 ms
P90             4907.0 ms
P95             5424.9 ms
P99             6447.5 ms
Maximum         8447.8 ms

Normal RimWorld observations:

Mean            2180.7 ms
Median          1913.2 ms
P95             4053.7 ms

Large RimWorld observations:

Mean            4363.8 ms
Median          3845.8 ms
P95             6462.2 ms

Prefill:
Median          522.2 tok/s

Decode:
Median          197.2 tok/s

Threshold distribution (successful needle_wall_ms):

bucket | count | percent
--- | --- | ---
<=250 ms | 0 | 0.0
250-500 ms | 0 | 0.0
500-750 ms | 0 | 0.0
750-1000 ms | 54 | 10.8
1-2 sec | 173 | 34.6
2-5 sec | 225 | 45.0
>5 sec | 48 | 9.6

By category (successful needle_wall_ms):

category | n | mean | median | p95
--- | --- | --- | --- | ---
CORPUS_REALISTIC | 100 | 1859.2 | 1497.8 | 3898.7
LARGE_RIMWORLD | 100 | 4363.8 | 3845.8 | 6462.2
SIMPLE | 100 | 1182.2 | 933.7 | 2058.6
NORMAL_RIMWORLD | 100 | 2180.7 | 1913.2 | 4053.7
TOOL_STRESS | 100 | 3514.1 | 2827.5 | 5162.1

Input-size buckets (successful needle_wall_ms):

bucket | n | mean | median | p95
--- | --- | --- | --- | ---
<2K chars | 299 | 1740.0 | 1525.7 | 3847.6
2-5K | 147 | 3617.9 | 3228.4 | 5284.1
5-10K | 54 | 4776.0 | 4259.0 | 6841.1
10-20K | 0 | null | null | null
>20K | 0 | null | null | null

Latency over measured order (successful):

requests | n | mean | p95
--- | --- | --- | ---
1-100 | 100 | 2641.4 | 5216.1
101-200 | 100 | 2558.6 | 5248.3
201-300 | 100 | 2686.4 | 5614.9
301-400 | 100 | 2532.8 | 5063.6
401-500 | 100 | 2680.6 | 5431.2

Correlations with needle_wall_ms (successful):

pair | pearson r
--- | ---
prompt_chars_vs_needle_wall_ms | 0.8
tool_count_vs_needle_wall_ms | 0.5
tool_schema_chars_vs_needle_wall_ms | 0.5
reasoning_chars_vs_needle_wall_ms | 0.3
function_call_count_vs_needle_wall_ms | 0.2
prefill_tps_vs_needle_wall_ms | -0.5
decode_tps_vs_needle_wall_ms | -0.1

Python stages versus Needle wall (successful):

prompt_build_ms median 0.1 ms
reset_ms median 0.9 ms
response_parse_ms median 0.0 ms
semantic_validation_ms median 0.0 ms
policy_validation_ms median 0.0 ms
planner_total minus needle_wall median 1.1 ms

Adapter comparison (separate from the measured set):

n 50
raw complete median 2549.7 ms
adapter complete median 2165.0 ms
adapter planner_total median 2166.2 ms
adapter overhead median 1.1 ms
adapter overhead 0.05 percent of adapter needle wall

Top slowest requests:

request | category | scenario | chars | tools | wall_ms | prefill | decode | calls | empty | >P95 | >P99
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
235 | LARGE_RIMWORLD | LARGE_RIMWORLD-048 | 4867 | 12 | 8447.8 | 224.4 | 216.2 | 2 | False | True | True
5 | LARGE_RIMWORLD | LARGE_RIMWORLD-032 | 5247 | 12 | 7433.1 | 370.3 | 105.9 | 2 | False | True | True
32 | LARGE_RIMWORLD | LARGE_RIMWORLD-051 | 5814 | 12 | 7099.4 | 494.2 | 84.7 | 1 | False | True | True
264 | LARGE_RIMWORLD | LARGE_RIMWORLD-035 | 5858 | 12 | 6896.5 | 345.3 | 224.1 | 2 | False | True | True
255 | LARGE_RIMWORLD | LARGE_RIMWORLD-066 | 5089 | 12 | 6811.4 | 293.7 | 221.1 | 2 | False | True | True
216 | LARGE_RIMWORLD | LARGE_RIMWORLD-034 | 5577 | 12 | 6443.8 | 498.7 | 59.3 | 3 | False | True | False
102 | LARGE_RIMWORLD | LARGE_RIMWORLD-090 | 5724 | 12 | 6417.8 | 358.1 | 221.2 | 3 | False | True | False
223 | LARGE_RIMWORLD | LARGE_RIMWORLD-065 | 5290 | 12 | 6287.4 | 339.6 | 209.7 | 2 | False | True | False
39 | LARGE_RIMWORLD | LARGE_RIMWORLD-027 | 5315 | 12 | 6227.1 | 416.0 | 53.0 | 1 | False | True | False
488 | LARGE_RIMWORLD | LARGE_RIMWORLD-044 | 5401 | 12 | 6213.1 | 353.2 | 220.3 | 2 | False | True | False
185 | LARGE_RIMWORLD | LARGE_RIMWORLD-007 | 5590 | 12 | 6201.6 | 346.1 | 220.0 | 1 | False | True | False
405 | LARGE_RIMWORLD | LARGE_RIMWORLD-021 | 5381 | 12 | 6130.2 | 349.2 | 222.6 | 2 | False | True | False
463 | LARGE_RIMWORLD | LARGE_RIMWORLD-091 | 4724 | 12 | 6117.2 | 317.7 | 175.1 | 3 | False | True | False
365 | LARGE_RIMWORLD | LARGE_RIMWORLD-042 | 5301 | 12 | 6093.7 | 369.4 | 77.9 | 1 | False | True | False
379 | LARGE_RIMWORLD | LARGE_RIMWORLD-092 | 5334 | 12 | 6070.0 | 399.1 | 60.7 | 1 | False | True | False
460 | LARGE_RIMWORLD | LARGE_RIMWORLD-020 | 4892 | 12 | 5953.9 | 330.3 | 215.5 | 3 | False | True | False
124 | LARGE_RIMWORLD | LARGE_RIMWORLD-010 | 5188 | 12 | 5915.6 | 348.9 | 223.6 | 2 | False | True | False
348 | LARGE_RIMWORLD | LARGE_RIMWORLD-017 | 5204 | 12 | 5868.0 | 344.4 | 226.7 | 2 | False | True | False
193 | LARGE_RIMWORLD | LARGE_RIMWORLD-069 | 4760 | 12 | 5739.9 | 328.9 | 151.1 | 2 | False | True | False
166 | LARGE_RIMWORLD | LARGE_RIMWORLD-070 | 5165 | 12 | 5702.6 | 344.5 | 222.2 | 1 | False | True | False

Initialization (excluded from the measured set):

import_ms 6.2
constructor_ms 711.1
first_inference_ms 1118.5

Environment:

timestamp_utc: 2026-09-22T06:48:15.684466+00:00
os: Windows-11-10.0.26200-SP0
cactus_needle: 3.0.4
needle_generation: 3
cpu_model: AMD64 Family 25 Model 68 Stepping 1, AuthenticAMD
logical_cpus: 16
physical_cpus: None
cpu_frequency_mhz: None
ram_total_mb: 16200.1406
ram_available_mb: 1183.2031
process_architecture: 64bit
weights_path: runtime\models\needle3.cact
weights_size: 35335380
weights_sha256: c9d915eca282ed42d1a09b143b592adb4cc6744ffe2d294adf5cfc5548170c38
rimworld_process_running: False

Answers from this run:

1. Needle normally sub-second: no (median 2341.9 ms).
2. Calls >1 second: 446 (89.2 percent of successful calls).
3. Calls >2 seconds: 273 (54.6 percent of successful calls).
4. Calls >5 seconds: 48 (9.6 percent of successful calls).
5. Slowest prompt category by median needle_wall_ms: LARGE_RIMWORLD (median 3845.8 ms).
6. Larger input materially increases latency: yes. Lowest bucket <2K chars median 1525.7 ms; highest bucket 5-10K median 4259.0 ms. Material means the highest populated bucket median is at least 25 percent above the lowest.
7. Full tool-schema prompt materially increases latency: yes. TOOL_STRESS median 2827.5 ms versus NORMAL_RIMWORLD median 1913.2 ms. Material means TOOL_STRESS is at least 25 percent slower. TOOL_STRESS embeds the production schema JSON in the commander brief; the agent is still constructed once with the full semantic catalogue.
8. Latency stable over the measured run: yes. First group 1-100 mean 2641.4 ms; last group 401-500 mean 2680.6 ms; ratio 1.0. Stable means the last-group mean stays within 25 percent of the first-group mean.
9. Slow-call stage signal: token counts were absent, so prefill_ms and decode_ms were not derived. Pearson r of prefill_tps versus wall is -0.5; decode_tps versus wall is -0.1. A more negative r means that throughput fell as wall time rose.
10. Python prompt/validation overhead versus Needle wall: median 1.1 ms (0.05 percent of median needle_wall_ms).
