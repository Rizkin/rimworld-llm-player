# Cloud qualification REPORT

- run_id: `20260922T164452Z`
- result: `FAIL`
- grand_provider_success: `false`
- commander_provider_success: `true`
- failure_class: `SCHEMA_REJECTED`

## Grand

- requested_model: `openai/gpt-5.6-sol-pro`
- resolved_model: `openai/gpt-5.6-sol-pro`
- provider: `OpenAI`
- http_status: `None`
- latency_ms: `87893.1`
- ttft_ms: `87646.4`
- tokens: in=`30422` out=`10764` cached=`15330`
- cost_usd: `0.14089`
- schema_valid: `True`
- conversion_valid: `False`
- failure_class: `SCHEMA_REJECTED`

## Commander

- requested_model: `~deepseek/deepseek-flash-latest`
- resolved_model: `deepseek/deepseek-v4.1-flash`
- provider: `Makora`
- http_status: `200`
- latency_ms: `8082.3`
- ttft_ms: `8053.2`
- tokens: in=`1644` out=`2027` cached=`1024`
- cost_usd: `0.002624544`
- schema_valid: `True`
- conversion_valid: `True`
- failure_class: `None`

## Notes

- No RimWorld launch.
- Fallback doctrine is not PASS.
- hierarchy_cloud_preflight is not this gate.
