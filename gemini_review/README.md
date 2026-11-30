# Gemini review module (standalone)

A separate, self-contained client for Google's Gemini API. It is not yet connected
to the case-pack pipeline in `Blacklitt_Sherlock_Case_Pack/`.

## Files

- `gemini_client.py`: `generate()` and `list_models()`, using only the Python standard library.
- `test_gemini_client.py`: offline unit tests and two live connection tests.

## Model

Default: `gemini-3-flash-preview`. It works on the free tier.
`gemini-3.1-pro-preview` returns a free-tier quota of 0 and cannot be used on this plan.
`gemini-3.6-flash` returned HTTP 503 (high demand) during testing.

## API key

The key is never stored in the repository.

- Locally: `export GEMINI_API_KEY=...` in your own shell.
- In the cloud environment: the key is saved as a network secret for
  `generativelanguage.googleapis.com` (header `x-goog-api-key`), and the proxy adds it.

## Run the tests

```bash
cd gemini_review
python -m unittest -v test_gemini_client
```

The offline tests run without a key. The live tests call the API and need either
`GEMINI_API_KEY` or the proxy-injected key.
