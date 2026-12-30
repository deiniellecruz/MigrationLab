# Model providers

Status: experimental, 2026-12-27. **Written against mocked HTTP only.** No request has been sent to Ollama, OpenAI, Groq or Anthropic. The endpoint references were checked against provider documentation. Live behavior and review quality remain unverified.

The default is unchanged: with `MIGPROTO_LLM_PROVIDER` unset, or set to `vllm`, the client sends the same requests and records the same metadata as before.

## Settings

| Variable | For a provider other than vLLM |
|---|---|
| `MIGPROTO_LLM_PROVIDER` | `ollama`, `openai`, `groq` or `anthropic`, in lower case |
| `MIGPROTO_LLM_BASE_URL` | Required. No default is assumed |
| `MIGPROTO_LLM_MODEL` | Required |
| `MIGPROTO_LLM_API_KEY` | Required, except for `ollama` |
| `MIGPROTO_LLM_MAX_COMPLETION_TOKENS` | Required, so that every call is reserved against the token budget before it is sent |
| `MIGPROTO_LLM_TEMPERATURE`, `MIGPROTO_LLM_TOP_P` | Optional. Sent only when set; otherwise recorded as null, because the provider's default is unknown |
| `MIGPROTO_LLM_TIMEOUT`, `MIGPROTO_LLM_COMPACT_RETRIES` | Work as for vLLM |

```bash
export MIGPROTO_LLM_PROVIDER=ollama
export MIGPROTO_LLM_BASE_URL=http://localhost:11434/v1
export MIGPROTO_LLM_MODEL="<model name>"
export MIGPROTO_LLM_MAX_COMPLETION_TOKENS=8192
```

| Provider | Usual base URL | Output limit field | JSON mode |
|---|---|---|---|
| `ollama` | `http://localhost:11434/v1` | `max_tokens` | `json_object` |
| `openai` | `https://api.openai.com/v1` | `max_completion_tokens` | `json_object` |
| `groq` | `https://api.groq.com/openai/v1` | `max_completion_tokens` | `json_object` |
| `anthropic` | `https://api.anthropic.com/v1` | `max_tokens` | None, prompt only |

Endpoint references for the client settings. [Ollama](https://docs.ollama.com/api/openai-compatibility) · [OpenAI](https://platform.openai.com/docs/api-reference/chat/create) · [Groq](https://console.groq.com/docs/openai) · [Anthropic](https://platform.claude.com/docs/en/api/openai-sdk)

Hosted providers send prompts, including schema and code excerpts, to a third party and may cost money. Follow the repository's rules on approval, and on the 33B limit for small-model systems. The [contributing guide](contributing.md#optional-model-experiments) lists free options to investigate and checks to run first.

## Refused before anything is sent

- An unknown provider name, or a missing required setting.
- vLLM settings: `MIGPROTO_LLM_THINKING_BUDGET`, `MIGPROTO_LLM_REASONING`, `MIGPROTO_LLM_FORCE_NONEMPTY`, `MIGPROTO_REASONING_PARSER`, `MIGPROTO_PREFIX_CACHING`, `MIGPROTO_BREV_INSTANCE`, or a `MIGPROTO_SERVING_BACKEND` that names something else.
- A base URL with credentials, a query or a fragment, because the URL is recorded. Hosted providers also need HTTPS, except on loopback.
- A key with spaces, line breaks or non-ASCII characters.
- A temperature outside 0 to 2 (0 to 1 for `anthropic`), or a top-p outside 0 to 1.
- A response schema that the local check cannot fully check.

## How calls differ from vLLM

- **Request.** Only the model, messages, output limit, any sampling values you set and, where listed, JSON mode. Redirects are not followed.
- **Structured output.** The server does not enforce the schema. It is added to the last message as text, and each reply is checked locally. An invalid reply uses the usual retries. The transcript shows the messages as sent.
- **Prompt size.** There is no shared way to count tokens first, so the client reserves one token per UTF-8 byte of the messages plus 256. This is usually several times the real count. The unused part is released after the reply, but **a review with the default budget of 40,000 tokens may be refused although it would have fit**. Raise `max_total_tokens` in the review request if so. It is an estimate, not a guarantee: a reply that reports more than was reserved stops the review.
- **Missing usage.** A reply without usable prompt and completion counts is recorded but not used. Its reservation is kept and the review ends `INCOMPLETE`, with no retry.
- **Failed requests.** HTTP errors and timeouts are retried and keep their reservations, as with vLLM. The key is removed from error text, and the body of a 401 or 403 is withheld.
- **Records.** `serving_metadata()` adds `llm_provider`, `structured_output`, `output_limit_field` and `prompt_token_count`, and sets `serving_backend` to the provider. Langfuse tracing works as before.

Keep these results apart from the vLLM results. The prompt, decoding, sampling and token reservation all differ.

## Known limits

- Some models reject `temperature` or `top_p`, or both together. This is not checked in advance. The provider's error uses up the retries.
- Ollama can silently cut a prompt that exceeds its context window. Set the window on the server; the client cannot see it.
- Thinking cannot be controlled. It counts toward the output limit where the provider counts it, so allow room for it.
- `Retry-After` and rate limits are not handled. Retries are immediate.
- The dashboard chat always sets a thinking budget, so with another provider it sends nothing and answers from recorded facts. `scripts/evaluation/compare_fixes.py` is refused for the same reason.
- **Do not use `research/evaluation/gym/eval_policy.py` with this setting.** It builds its own vLLM request and bypasses this client's checks. The cluster batch scripts are also for vLLM only.

## Tests

```bash
uv run --offline --no-sync --no-env-file pytest -q tests/agents/client/test_compatible_transport.py tests/agents/client/test_llm.py
```

The tests replace `requests.post` and block other `requests` traffic. They cover the default request and metadata, each provider's request, refused settings, budgets, missing usage, retries, tracing and key redaction. Before calling a provider supported, make one small approved live call and record the model, date and result here.
