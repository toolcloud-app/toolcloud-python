<p align="center">
  <img src="https://raw.githubusercontent.com/toolcloud-app/toolcloud-python/main/.github/logo.png" alt="Tool Cloud" width="96" height="96">
</p>

<h1 align="center">Tool Cloud for Python</h1>

<p align="center">Convert, compress and edit images, video, audio, vector and text files with one API call.</p>

<p align="center">
  <a href="https://pypi.org/project/toolcloud/"><img src="https://img.shields.io/pypi/v/toolcloud?color=2f7dc4" alt="PyPI version"></a>
  <a href="https://github.com/toolcloud-app/toolcloud-python/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-2f7dc4" alt="MIT license"></a>
  <a href="https://pypi.org/project/toolcloud/"><img src="https://img.shields.io/pypi/pyversions/toolcloud?color=2f7dc4" alt="Python versions"></a>
</p>

## Install

```bash
pip install toolcloud
```

Requires Python 3.9+. The package also installs the `toolcloud` command-line tool (see [Command line](#command-line)).

Create an API key under **Settings → API keys** on [tool-cloud.com](https://www.tool-cloud.com/settings/), then set it:

```bash
export TOOLCLOUD_API_KEY=your_api_key
```

## Quick start

```python
from toolcloud import ToolCloud

tc = ToolCloud()  # reads TOOLCLOUD_API_KEY

result = tc.run("resize", file="photo.jpg", params={"width": 800, "height": 600})
result.save("out/")
```

## Usage

Run any of the 160+ tools by name. Pass a file, several files, a file URL or text, depending on the tool.

```python
tc.run("count_words", text="Hello world").text
tc.run("png_to_webp_converter", file_url="https://example.com/a.png")
tc.run("images_to_pdf", files=["1.jpg", "2.jpg"])
tc.run("qr_generator", params={"url": "https://www.tool-cloud.com"})
```

Find tools and check your balance:

```python
for tool in tc.tools.list(category="image", query="resize"):
    print(tool.name, tool.cost)

tc.tools.get("resize").parameters  # JSON Schema for params
tc.account().credits
```

Results have `filename`, `mime_type`, `file_size`, `download_url`, `text` (for text output), `content()` and `save(path)`. Outputs are kept for 7 days.

For long jobs, submit and wait separately:

```python
task = tc.submit("compress_video", file="clip.mp4")
task = tc.tasks.wait(task.id, timeout=600)
```

Async works the same way:

```python
from toolcloud import AsyncToolCloud

async with AsyncToolCloud() as tc:
    result = await tc.run("resize", file="photo.jpg", params={"width": 800})
    await result.save("out/")
```

### Errors

All errors extend `ToolCloudError`.

| Error | Meaning |
|---|---|
| `AuthError` | Missing or invalid API key |
| `InsufficientCreditsError` | Not enough credits |
| `ValidationError` | Invalid parameters or input |
| `NotFoundError` | Unknown tool or task |
| `RateLimitError` | Too many requests |
| `ToolError` | The job failed |
| `TaskTimeout` | The job didn't finish in time |
| `ServerError` | Something went wrong on our side |

## Command line

The `toolcloud` command is included. It uses the same `TOOLCLOUD_API_KEY`.

```bash
toolcloud tools "png webp"
toolcloud run resize photo.jpg -p width=800 -p height=600 -o out/
toolcloud run count_words --text "hello there"
toolcloud account
```

Run `toolcloud --help` to see every command.

## Links

- [PyPI: toolcloud](https://pypi.org/project/toolcloud/)
- [Documentation](https://www.tool-cloud.com/docs/)
- JavaScript SDK: [npm: @toolcloud/sdk](https://www.npmjs.com/package/@toolcloud/sdk)
- MCP server for AI assistants: [PyPI: toolcloud-mcp](https://pypi.org/project/toolcloud-mcp/)
- [Hosted MCP server](https://mcp.tool-cloud.com): nothing to install
- [Website](https://www.tool-cloud.com)
- [Changelog](https://github.com/toolcloud-app/toolcloud-python/blob/main/CHANGELOG.md) · [Source on GitHub](https://github.com/toolcloud-app/toolcloud-python) · [Report an issue](https://github.com/toolcloud-app/toolcloud-python/issues)
- Support: [support@tool-cloud.com](mailto:support@tool-cloud.com)

## License

[MIT](https://github.com/toolcloud-app/toolcloud-python/blob/main/LICENSE)
