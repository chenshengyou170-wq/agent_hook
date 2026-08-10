# Terminology ledger

| Canonical term | First-use definition | Usage rule |
|---|---|---|
| CodexScope | CodexScope Token observability system | Keep English capitalization |
| Provider | Remote model service provider | Do not alternate with “服务端平台” |
| Codex App Server | Local process assembling provider requests | Keep full form |
| Request Token Tap | Local HTTP/SSE request-boundary relay | Capitalize consistently |
| Tokenization | Converting model input into token IDs | Keep English in formulas |
| Token ID | Vocabulary index assigned by the tokenizer | Distinguish from token count |
| tiktoken | OpenAI public tokenizer library | Lowercase |
| o200k_base | GPT-5-family tokenizer fallback | Monospace spelling |
| context_complete | Whether locally observable request context is complete | Code spelling on slides |
| Partial | Incomplete request-body observation | Capitalized status label |
| Preflight | Count-only observation before generation | Distinguish Codex and Provider sources |
| Official Usage | Provider-reported completed usage | Treat as official aggregate truth |
| Residual | Official count minus locally observed/estimated count | Never equate directly with reasoning tokens |
| Lower Bound | Already observed portion of the live call | Keep English label |
| p50 / p90 | Empirical residual quantiles | Not a formal confidence interval |
| estimate_not_billable | Estimate excluded from official billing totals | Preserve code spelling |
| Cached Input Tokens | Cached subset of Input Tokens | Never add to Input Tokens again |
| Reasoning Output Tokens | Reasoning subset of Output Tokens | Never add to Output Tokens again |
