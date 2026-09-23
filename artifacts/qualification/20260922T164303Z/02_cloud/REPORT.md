# Cloud qualification REPORT

- run_id: `20260922T164303Z`
- result: `FAIL`
- grand_provider_success: `false`
- commander_provider_success: `true`
- failure_class: `TIMEOUT`

## Grand

- requested_model: `openai/gpt-5.6-sol-pro`
- resolved_model: `None`
- provider: `openrouter`
- http_status: `None`
- latency_ms: `75601.1`
- ttft_ms: `None`
- tokens: in=`0` out=`0` cached=`0`
- cost_usd: `None`
- schema_valid: `False`
- conversion_valid: `False`
- failure_class: `TIMEOUT`

## Commander

- requested_model: `~deepseek/deepseek-flash-latest`
- resolved_model: `deepseek/deepseek-v4.1-flash`
- provider: `Makora`
- http_status: `200`
- latency_ms: `9167.9`
- ttft_ms: `9123.5`
- tokens: in=`1644` out=`1579` cached=`0`
- cost_usd: `0.002388`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Notes

- No RimWorld launch.
- Fallback doctrine is not PASS.
- hierarchy_cloud_preflight is not this gate.
