# Cloud qualification REPORT

- run_id: `20260923T034809Z`
- result: `PASS`
- grand_provider_success: `true`
- commander_provider_success: `true`
- failure_class: `none`

## Grand

- requested_model: `openai/gpt-5.6-sol-pro`
- resolved_model: `openai/gpt-5.6-sol-pro`
- provider: `OpenAI`
- http_status: `200`
- latency_ms: `77768.4`
- ttft_ms: `77352.7`
- tokens: in=`31116` out=`11271` cached=`11908`
- cost_usd: `0.1553911`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Commander

- requested_model: `~deepseek/deepseek-flash-latest`
- resolved_model: `deepseek/deepseek-v4.1-flash`
- provider: `Makora`
- http_status: `200`
- latency_ms: `4685.7`
- ttft_ms: `4621.1`
- tokens: in=`1644` out=`1523` cached=`0`
- cost_usd: `0.0023208`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Notes

- No RimWorld launch.
- Fallback doctrine is not PASS.
- hierarchy_cloud_preflight is not this gate.
