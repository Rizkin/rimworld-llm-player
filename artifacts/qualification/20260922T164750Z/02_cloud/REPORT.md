# Cloud qualification REPORT

- run_id: `20260922T164750Z`
- result: `PASS`
- grand_provider_success: `true`
- commander_provider_success: `true`
- failure_class: `none`

## Grand

- requested_model: `openai/gpt-5.6-sol-pro`
- resolved_model: `openai/gpt-5.6-sol-pro`
- provider: `OpenAI`
- http_status: `200`
- latency_ms: `87914.6`
- ttft_ms: `87649.3`
- tokens: in=`32046` out=`11784` cached=`10432`
- cost_usd: `0.1631544`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Commander

- requested_model: `~deepseek/deepseek-flash-latest`
- resolved_model: `deepseek/deepseek-v4.1-flash`
- provider: `Makora`
- http_status: `200`
- latency_ms: `7540.2`
- ttft_ms: `7495.3`
- tokens: in=`1644` out=`1717` cached=`0`
- cost_usd: `0.0025536`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Notes

- No RimWorld launch.
- Fallback doctrine is not PASS.
- hierarchy_cloud_preflight is not this gate.
