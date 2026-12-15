# toolcloud

The official Python client for the [Tool Cloud API](https://www.tool-cloud.com/docs/). It runs 160+ image, video, audio, vector and text tools in the cloud.

- Sync and async clients plus a `toolcloud` CLI. Fully typed, and the only dependency is `httpx`.
- Uploads, polling, downloads, retries and typed errors are handled for you.

```bash
pip install toolcloud
```

Source: [github.com/toolcloud-app/toolcloud-python](https://github.com/toolcloud-app/toolcloud-python).

To let an AI assistant use Tool Cloud, you don't need this package. Use the [MCP server](https://github.com/toolcloud-app/toolcloud-mcp) (`uvx toolcloud-mcp`) or the hosted one (see the end of this README).

## Quick start

```python
from toolcloud import ToolCloud

tc = ToolCloud()  # reads TOOLCLOUD_API_KEY

result = tc.run("resize", file="photo.jpg", params={"width": 800, "height": 600})
result.save("out/")  # → out/<result filename>
```

Create an API key under **Settings → API keys** on [tool-cloud.com](https://www.tool-cloud.com/settings/).

## Inputs

Each tool's `input` field (from `tc.tools.get(name)`) tells you what it takes:

| `input` | Pass |
|---|---|
| `file` | `file=`: a path, `bytes`, an open binary file, or `(filename, bytes)`; or `file_url=` |
| `files` | `files=[...]` (2+), or `file_urls=[...]` |
| `text` | `text="..."` (or a text `file=`) |
| `none` | only `params=` |

```python
tc.run("count_words", text="Hello world").text                 # text outputs come back inline
tc.run("png_to_webp_converter", file_url="https://example.com/a.png")
tc.run("images_to_pdf", files=["1.jpg", "2.jpg"])
tc.run("watermark", file="photo.jpg", extra_files={"watermark_file": "logo.png"},
       params={"watermark_type": "image"})
tc.run("qr_generator", params={"url": "https://www.tool-cloud.com"})
```

## Results

```python
result.filename, result.mime_type, result.file_size, result.download_url, result.expires_at
result.text       # inline output for text/JSON results (≤ 1 MB), else None
result.content()  # bytes (downloaded once, then cached)
result.save(path) # file or directory; default: current directory
```

Outputs are kept for 7 days.

## Finding tools

```python
for tool in tc.tools.list(category="image", query="resize"):
    print(tool.name, tool.cost, tool.input)
tc.tools.get("resize").parameters  # JSON Schema for params
tc.account().credits
```

## Submitting without waiting

```python
task = tc.submit("compress_video", file="clip.mp4")
# ...later
task = tc.tasks.wait(task.id, timeout=600)
```

`run` and `tasks.wait` poll with backoff: 1 s at first, growing ×1.5 up to 5 s. The default timeout is 300 s. Polling doesn't count toward your rate limit.

## Async

```python
from toolcloud import AsyncToolCloud

async with AsyncToolCloud() as tc:
    result = await tc.run("resize", file="photo.jpg", params={"width": 800, "height": 600})
    await result.save("out/")
```

## Errors

| Exception | When |
|---|---|
| `AuthError` | 401: missing/invalid API key |
| `InsufficientCreditsError` | 402: not enough credits (nothing charged) |
| `ValidationError` | 400/413: bad params, missing input, file too large |
| `NotFoundError` | 404: unknown tool or task |
| `RateLimitError` | 429: has `retry_after` (seconds) |
| `ServerError` | 5xx |
| `ToolError` | the job failed; has `.task` |
| `TaskTimeout` | the job didn't finish in time; has `.task` so you can keep polling (also a `TimeoutError`) |

All of them extend `ToolCloudError`, which has `status_code`, `error_code` and `body`.

GET requests are retried on 429, 502/503/504 and network errors, up to `max_retries`. Runs (POST) are only retried on 429 or when the connection couldn't be opened, because a job may already have been accepted and billed.

## CLI

```bash
export TOOLCLOUD_API_KEY=...
toolcloud tools "png webp"
toolcloud tool resize
toolcloud run resize photo.jpg -p width=800 -p height=600 -o out/
toolcloud run count_words --text "hello there"
toolcloud run png_to_webp_converter --url https://example.com/a.png
toolcloud account
```

## Options

```python
ToolCloud(api_key=None,      # default: TOOLCLOUD_API_KEY
          base_url=None,     # default: TOOLCLOUD_BASE_URL or https://www.tool-cloud.com
          timeout=60.0,      # per request, seconds
          max_retries=2,
          http_client=None)  # your own httpx.Client
```

## Using an AI assistant instead?

Tool Cloud is also a hosted MCP server at `https://mcp.tool-cloud.com`. See the [docs](https://www.tool-cloud.com/docs/#mcp).

## License

MIT
