"""Sync and async Tool Cloud clients. Both share request building, retry policy and error mapping (``_Base``)."""
from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import IO, Any, BinaryIO, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import httpx

from .errors import AuthError, TaskTimeout, ToolCloudError, ToolError, ValidationError, error_from_response
from .models import Account, ResultInfo, Task, Tool

try:
    from importlib.metadata import PackageNotFoundError, version as _pkg_version
    __version__ = _pkg_version('toolcloud')
except Exception:  # not installed (running from a source checkout)
    __version__ = '0.0.0'
DEFAULT_BASE_URL = 'https://www.tool-cloud.com'
MAX_RETRY_WAIT = 30.0

FileInput = Union[str, 'os.PathLike[str]', bytes, BinaryIO, Tuple[str, Union[bytes, BinaryIO]]]
"""A path, raw bytes, an open binary file, or a ``(filename, bytes_or_file)`` tuple."""


class _Uploads:
    """Opens file inputs for one request; rewinds them for retries and closes the ones it opened."""

    def __init__(self) -> None:
        self.parts: List[Tuple[str, Tuple[str, Any, str]]] = []
        self._opened: List[IO[bytes]] = []
        self._streams: List[IO[bytes]] = []

    def add(self, field: str, value: FileInput, default_name: str) -> None:
        if isinstance(value, tuple):
            name, content = value
        elif isinstance(value, (str, os.PathLike)):
            path = Path(value)
            content = path.open('rb')
            self._opened.append(content)
            name = path.name
        elif isinstance(value, (bytes, bytearray)):
            name, content = default_name, bytes(value)
        elif hasattr(value, 'read'):
            content = value
            name = Path(getattr(value, 'name', '') or default_name).name
        else:
            raise ValidationError(f'Unsupported file input for {field!r}: {type(value).__name__}')
        if hasattr(content, 'seek'):
            self._streams.append(content)  # type: ignore[arg-type]
        ctype = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        self.parts.append((field, (name, content, ctype)))

    def rewind(self) -> None:
        for stream in self._streams:
            try:
                stream.seek(0)
            except Exception:
                pass

    def close(self) -> None:
        for stream in self._opened:
            stream.close()


class _Base:
    def __init__(self, api_key: Optional[str], base_url: Optional[str], timeout: float, max_retries: int) -> None:
        key = api_key or os.environ.get('TOOLCLOUD_API_KEY')
        if not key:
            raise AuthError('No API key: pass api_key=... or set TOOLCLOUD_API_KEY')
        self.base_url = (base_url or os.environ.get('TOOLCLOUD_BASE_URL') or DEFAULT_BASE_URL).rstrip('/')
        self.timeout = timeout
        self.max_retries = max_retries
        self._headers = {'Authorization': f'Bearer {key}', 'User-Agent': f'toolcloud-python/{__version__}'}

    # ── request building ──

    def _url(self, path: str) -> str:
        return path if path.startswith(('http://', 'https://')) else f'{self.base_url}{path}'

    @staticmethod
    def _build_run(file: Optional[FileInput], files: Optional[Sequence[FileInput]], text: Optional[str],
                   file_url: Optional[str], file_urls: Optional[Sequence[str]],
                   extra_files: Optional[Mapping[str, FileInput]], extra_file_urls: Optional[Mapping[str, str]],
                   params: Optional[Mapping[str, Any]]) -> Tuple[Dict[str, Any], Optional[_Uploads]]:
        """httpx request kwargs for a run, plus the uploads to rewind/close (None for JSON bodies)."""
        uploading = file is not None or bool(files) or bool(extra_files)
        if uploading and (file_url or file_urls or extra_file_urls):
            raise ValidationError('Pass either uploaded files or file URLs, not both')
        if not uploading:
            body: Dict[str, Any] = {'params': dict(params or {})}
            if text is not None:
                body['text'] = text
            if file_url:
                body['file_url'] = file_url
            if file_urls:
                body['file_urls'] = list(file_urls)
            if extra_file_urls:
                body['extra_file_urls'] = dict(extra_file_urls)
            return {'json': body}, None
        uploads = _Uploads()
        try:
            if file is not None:
                uploads.add('file', file, 'file')
            for i, item in enumerate(files or []):
                uploads.add('files', item, f'file{i}')
            for field, item in (extra_files or {}).items():
                uploads.add(field, item, field)
        except Exception:
            uploads.close()
            raise
        data = {'params': json.dumps(dict(params or {}))}
        if text is not None:
            data['text'] = text
        return {'data': data, 'files': uploads.parts}, uploads

    # ── responses ──

    def _retry_delay(self, method: str, attempt: int, response: Optional[httpx.Response],
                     error: Optional[Exception]) -> Optional[float]:
        """Seconds to wait before retrying, or None to stop.

        A POST may have been accepted (and billed) before a 5xx or a dropped connection, so a POST is only retried
        on 429 or when the connection never got established.
        """
        if attempt >= self.max_retries:
            return None
        backoff = 0.5 * 2 ** attempt
        if error is not None:
            if method == 'GET' or isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
                return backoff
            return None
        assert response is not None
        if response.status_code == 429:
            try:
                return min(float(response.headers.get('Retry-After', '')), MAX_RETRY_WAIT)
            except ValueError:
                return backoff
        if method == 'GET' and response.status_code in (502, 503, 504):
            return backoff
        return None

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        if response.is_success:
            return
        try:
            body: Any = response.json()
        except ValueError:
            body = response.text or None
        raise error_from_response(response.status_code, body, response.headers.get('Retry-After'))

    @staticmethod
    def _submitted(tool: str, data: Dict[str, Any]) -> Task:
        return Task.from_json({**data, 'id': data.get('task_id'), 'tool': tool, 'status': data.get('status', 'pending')})

    @staticmethod
    def _finished(task: Task) -> Optional[Task]:
        if task.status == 'completed':
            return task
        if task.status in ('failed', 'cancelled'):
            raise ToolError(f'Task {task.id} {task.status}: {task.error or "unknown error"}', task)
        return None

    @staticmethod
    def _tools_query(category: Optional[str], query: Optional[str]) -> Dict[str, str]:
        out = {}
        if category:
            out['category'] = category
        if query:
            out['q'] = query
        return out


def _save_path(result: "Result", path: Union[str, 'os.PathLike[str]', None]) -> Path:
    target = Path(path) if path is not None else Path.cwd()
    if target.is_dir() or str(path or '').endswith(('/', '\\')):
        target.mkdir(parents=True, exist_ok=True)
        target = target / Path(result.filename or 'output').name
    return target


class Result(ResultInfo):
    """A finished job's output. ``content()`` downloads it; ``text`` holds text outputs inline."""

    def __init__(self, task: Task, client: "ToolCloud") -> None:
        assert task.result is not None
        super().__init__(**vars(task.result))
        self.task = task
        self._client = client
        self._content: Optional[bytes] = None

    def content(self) -> bytes:
        """Download the output file (cached)."""
        if self._content is None:
            self._content = self._client.download(self.download_url)
        return self._content

    def save(self, path: Union[str, 'os.PathLike[str]', None] = None) -> Path:
        """Save the output. ``path`` may be a file or a directory (default: current directory)."""
        target = _save_path(self, path)
        target.write_bytes(self.content())
        return target


class AsyncResult(ResultInfo):
    """Async twin of :class:`Result`."""

    def __init__(self, task: Task, client: "AsyncToolCloud") -> None:
        assert task.result is not None
        super().__init__(**vars(task.result))
        self.task = task
        self._client = client
        self._content: Optional[bytes] = None

    async def content(self) -> bytes:
        if self._content is None:
            self._content = await self._client.download(self.download_url)
        return self._content

    async def save(self, path: Union[str, 'os.PathLike[str]', None] = None) -> Path:
        target = _save_path(self, path)  # type: ignore[arg-type]
        target.write_bytes(await self.content())
        return target


# ── sync ──────────────────────────────────────────────────────────────────────────────────────────

class _Tools:
    def __init__(self, client: "ToolCloud") -> None:
        self._c = client

    def list(self, category: Optional[str] = None, query: Optional[str] = None) -> List[Tool]:
        """Search the tool catalog."""
        data = self._c._json('GET', '/api/v1/tools', params=self._c._tools_query(category, query))
        return [Tool.from_json(t) for t in data['tools']]

    def get(self, name: str) -> Tool:
        """One tool, including the JSON Schema of its params."""
        return Tool.from_json(self._c._json('GET', f'/api/v1/tools/{name}')['tool'])


class _Tasks:
    def __init__(self, client: "ToolCloud") -> None:
        self._c = client

    def get(self, task_id: str) -> Task:
        return Task.from_json(self._c._json('GET', f'/api/v1/tasks/{task_id}')['task'])

    def wait(self, task_id: str, timeout: float = 300, poll_interval: float = 1.0) -> Task:
        """Poll until completed. Raises ToolError if the job fails, TaskTimeout after ``timeout`` seconds."""
        deadline = time.monotonic() + timeout
        delay = poll_interval
        while True:
            task = self.get(task_id)
            if self._c._finished(task):
                return task
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TaskTimeout(f'Task {task_id} did not finish within {timeout}s', task)
            time.sleep(min(delay, remaining))
            delay = min(delay * 1.5, 5.0)


class ToolCloud(_Base):
    """Client for the Tool Cloud API (https://www.tool-cloud.com/docs/).

    >>> tc = ToolCloud()  # reads TOOLCLOUD_API_KEY
    >>> tc.run("resize", file="photo.jpg", params={"width": 800, "height": 600}).save("out/")
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 60.0,
                 max_retries: int = 2, http_client: Optional[httpx.Client] = None) -> None:
        super().__init__(api_key, base_url, timeout, max_retries)
        self._http = http_client or httpx.Client(timeout=timeout, follow_redirects=True)
        self.tools = _Tools(self)
        self.tasks = _Tasks(self)

    def __enter__(self) -> "ToolCloud":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def submit(self, tool: str, *, file: Optional[FileInput] = None, files: Optional[Sequence[FileInput]] = None,
               text: Optional[str] = None, file_url: Optional[str] = None, file_urls: Optional[Sequence[str]] = None,
               extra_files: Optional[Mapping[str, FileInput]] = None,
               extra_file_urls: Optional[Mapping[str, str]] = None,
               params: Optional[Mapping[str, Any]] = None) -> Task:
        """Submit a job and return immediately with a pending Task."""
        kwargs, uploads = self._build_run(file, files, text, file_url, file_urls, extra_files, extra_file_urls, params)
        try:
            data = self._json('POST', f'/api/v1/tools/{tool}/run', uploads=uploads, **kwargs)
        finally:
            if uploads:
                uploads.close()
        return self._submitted(tool, data)

    def run(self, tool: str, *, timeout: float = 300, poll_interval: float = 1.0, **inputs: Any) -> Result:
        """Submit a job, wait for it, and return the Result. Takes the same inputs as :meth:`submit`."""
        task = self.submit(tool, **inputs)
        return Result(self.tasks.wait(task.id, timeout=timeout, poll_interval=poll_interval), self)

    def account(self) -> Account:
        """Credit balance of the account behind the API key."""
        return Account.from_json(self._json('GET', '/api/v1/me')['account'])

    def download(self, url: str) -> bytes:
        return self._send('GET', url).content

    def _json(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        return self._send(method, path, **kwargs).json()

    def _send(self, method: str, path: str, uploads: Optional[_Uploads] = None, **kwargs: Any) -> httpx.Response:
        attempt = 0
        while True:
            if uploads:
                uploads.rewind()
            try:
                response = self._http.request(method, self._url(path), headers=self._headers, **kwargs)
            except httpx.TransportError as exc:
                delay = self._retry_delay(method, attempt, None, exc)
                if delay is None:
                    raise ToolCloudError(f'Network error: {exc}') from exc
            else:
                delay = self._retry_delay(method, attempt, response, None) if not response.is_success else None
                if delay is None:
                    self._raise_for(response)
                    return response
            time.sleep(delay)
            attempt += 1


# ── async ─────────────────────────────────────────────────────────────────────────────────────────

class _AsyncTools:
    def __init__(self, client: "AsyncToolCloud") -> None:
        self._c = client

    async def list(self, category: Optional[str] = None, query: Optional[str] = None) -> List[Tool]:
        data = await self._c._json('GET', '/api/v1/tools', params=self._c._tools_query(category, query))
        return [Tool.from_json(t) for t in data['tools']]

    async def get(self, name: str) -> Tool:
        return Tool.from_json((await self._c._json('GET', f'/api/v1/tools/{name}'))['tool'])


class _AsyncTasks:
    def __init__(self, client: "AsyncToolCloud") -> None:
        self._c = client

    async def get(self, task_id: str) -> Task:
        return Task.from_json((await self._c._json('GET', f'/api/v1/tasks/{task_id}'))['task'])

    async def wait(self, task_id: str, timeout: float = 300, poll_interval: float = 1.0) -> Task:
        deadline = time.monotonic() + timeout
        delay = poll_interval
        while True:
            task = await self.get(task_id)
            if self._c._finished(task):
                return task
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TaskTimeout(f'Task {task_id} did not finish within {timeout}s', task)
            await asyncio.sleep(min(delay, remaining))
            delay = min(delay * 1.5, 5.0)


class AsyncToolCloud(_Base):
    """Async client with the same surface as :class:`ToolCloud`."""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 60.0,
                 max_retries: int = 2, http_client: Optional[httpx.AsyncClient] = None) -> None:
        super().__init__(api_key, base_url, timeout, max_retries)
        self._http = http_client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        self.tools = _AsyncTools(self)
        self.tasks = _AsyncTasks(self)

    async def __aenter__(self) -> "AsyncToolCloud":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def submit(self, tool: str, *, file: Optional[FileInput] = None,
                     files: Optional[Sequence[FileInput]] = None, text: Optional[str] = None,
                     file_url: Optional[str] = None, file_urls: Optional[Sequence[str]] = None,
                     extra_files: Optional[Mapping[str, FileInput]] = None,
                     extra_file_urls: Optional[Mapping[str, str]] = None,
                     params: Optional[Mapping[str, Any]] = None) -> Task:
        kwargs, uploads = self._build_run(file, files, text, file_url, file_urls, extra_files, extra_file_urls, params)
        try:
            data = await self._json('POST', f'/api/v1/tools/{tool}/run', uploads=uploads, **kwargs)
        finally:
            if uploads:
                uploads.close()
        return self._submitted(tool, data)

    async def run(self, tool: str, *, timeout: float = 300, poll_interval: float = 1.0,
                  **inputs: Any) -> AsyncResult:
        task = await self.submit(tool, **inputs)
        return AsyncResult(await self.tasks.wait(task.id, timeout=timeout, poll_interval=poll_interval), self)

    async def account(self) -> Account:
        return Account.from_json((await self._json('GET', '/api/v1/me'))['account'])

    async def download(self, url: str) -> bytes:
        return (await self._send('GET', url)).content

    async def _json(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        return (await self._send(method, path, **kwargs)).json()

    async def _send(self, method: str, path: str, uploads: Optional[_Uploads] = None,
                    **kwargs: Any) -> httpx.Response:
        attempt = 0
        while True:
            if uploads:
                uploads.rewind()
            try:
                response = await self._http.request(method, self._url(path), headers=self._headers, **kwargs)
            except httpx.TransportError as exc:
                delay = self._retry_delay(method, attempt, None, exc)
                if delay is None:
                    raise ToolCloudError(f'Network error: {exc}') from exc
            else:
                delay = self._retry_delay(method, attempt, response, None) if not response.is_success else None
                if delay is None:
                    self._raise_for(response)
                    return response
            await asyncio.sleep(delay)
            attempt += 1
