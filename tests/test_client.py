import json
from unittest import mock

import httpx
import pytest
import respx

import toolcloud
from toolcloud import (AsyncToolCloud, AuthError, InsufficientCreditsError, NotFoundError, RateLimitError,
                       ServerError, TaskTimeout, ToolCloud, ToolCloudError, ToolError, ValidationError)
from toolcloud.cli import main

BASE = 'https://api.test'


def task(status, **extra):
    return {'success': True, 'task': {'id': 't1', 'tool': 'resize', 'status': status, 'progress': 0, 'error': None,
                                      'result': None, **extra}}


def completed(**result):
    return task('completed', progress=100, result={
        'download_id': 7, 'filename': 'out.png', 'file_size': 3, 'mime_type': 'image/png',
        'download_url': f'{BASE}/media/download/7/', 'expires_at': '2026-10-13T00:00:00Z', **result})


@pytest.fixture
def tc():
    with ToolCloud(api_key='k', base_url=BASE + '/') as client:
        yield client


@pytest.fixture(autouse=True)
def no_sleep():
    with mock.patch('toolcloud._client.time.sleep') as sleep:
        yield sleep


def multipart_fields(request):
    """Parse a multipart request body into {name: [(filename, content)]}."""
    ctype = request.headers['content-type']
    boundary = ctype.split('boundary=')[1].encode()
    fields = {}
    for part in request.content.split(b'--' + boundary)[1:-1]:
        head, _, body = part.strip(b'\r\n').partition(b'\r\n\r\n')
        head = head.decode()
        name = head.split('name="')[1].split('"')[0]
        filename = head.split('filename="')[1].split('"')[0] if 'filename="' in head else None
        fields.setdefault(name, []).append((filename, body))
    return fields


# ── config ──

def test_env_config(monkeypatch):
    monkeypatch.setenv('TOOLCLOUD_API_KEY', 'env-key')
    monkeypatch.setenv('TOOLCLOUD_BASE_URL', 'https://env.test')
    with respx.mock:
        route = respx.get('https://env.test/api/v1/me').respond(
            json={'success': True, 'account': {'username': 'u', 'credits': 5, 'free_credits': 1}})
        account = ToolCloud().account()
    assert (account.username, account.credits, account.free_credits) == ('u', 5.0, 1.0)
    assert route.calls[0].request.headers['authorization'] == 'Bearer env-key'
    assert route.calls[0].request.headers['user-agent'] == f'toolcloud-python/{toolcloud.__version__}'


def test_missing_key(monkeypatch):
    monkeypatch.delenv('TOOLCLOUD_API_KEY', raising=False)
    with pytest.raises(AuthError):
        ToolCloud()


def test_default_base_url(monkeypatch):
    monkeypatch.delenv('TOOLCLOUD_BASE_URL', raising=False)
    assert ToolCloud(api_key='k').base_url == 'https://www.tool-cloud.com'


# ── tools ──

@respx.mock
def test_tools_list_and_get(tc):
    raw = {'name': 'resize', 'display_name': 'Resize', 'category': 'image', 'cost': 2, 'input': 'file',
           'supported_formats': ['png'], 'parameters': {'type': 'object', 'properties': {}, 'required': []}}
    route = respx.get(f'{BASE}/api/v1/tools').respond(json={'success': True, 'count': 1, 'tools': [raw]})
    [tool] = tc.tools.list(category='image', query='resize')
    assert dict(route.calls[0].request.url.params) == {'category': 'image', 'q': 'resize'}
    assert (tool.name, tool.display_name, tool.input, tool.extra_files, tool.raw) == ('resize', 'Resize', 'file', [], raw)
    respx.get(f'{BASE}/api/v1/tools/count_words').respond(json={'success': True, 'tool': {'name': 'count_words', 'input': 'text'}})
    assert tc.tools.get('count_words').input == 'text'


# ── submit ──

@respx.mock
def test_submit_multipart_variants(tc, tmp_path):
    path = tmp_path / 'a.png'
    path.write_bytes(b'\x89PNG')
    route = respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1', 'status': 'pending'})
    task_ = tc.submit('resize', file=path, extra_files={'watermark_file': ('logo.png', b'L')}, params={'width': 4})
    assert (task_.id, task_.status, task_.tool) == ('t1', 'pending', 'resize')
    fields = multipart_fields(route.calls[0].request)
    assert fields['file'] == [('a.png', b'\x89PNG')]
    assert fields['watermark_file'] == [('logo.png', b'L')]
    assert json.loads(fields['params'][0][1]) == {'width': 4}


@respx.mock
def test_submit_files_bytes_and_fileobj(tc, tmp_path):
    (tmp_path / 'b.jpg').write_bytes(b'B')
    route = respx.post(f'{BASE}/api/v1/tools/images_to_pdf/run').respond(202, json={'success': True, 'task_id': 't1'})
    with open(tmp_path / 'b.jpg', 'rb') as fh:
        tc.submit('images_to_pdf', files=[b'A', fh])
    assert multipart_fields(route.calls[0].request)['files'] == [('file0', b'A'), ('b.jpg', b'B')]


@respx.mock
def test_submit_json_body_for_text_params_and_urls(tc):
    route = respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1'})
    tc.submit('resize', file_url='https://x.test/a.png', params={'width': 4})
    assert json.loads(route.calls[0].request.content) == {'params': {'width': 4}, 'file_url': 'https://x.test/a.png'}
    route = respx.post(f'{BASE}/api/v1/tools/count_words/run').respond(202, json={'success': True, 'task_id': 't2'})
    tc.submit('count_words', text='one two')
    assert json.loads(route.calls[0].request.content) == {'params': {}, 'text': 'one two'}


def test_submit_rejects_mixed_inputs(tc):
    with pytest.raises(ValidationError):
        tc.submit('resize', file=b'x', file_url='https://x.test/a.png')


# ── run / results ──

@respx.mock
def test_run_polls_and_downloads(tc, tmp_path, no_sleep):
    respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').mock(side_effect=[
        httpx.Response(200, json=task('pending')), httpx.Response(200, json=task('running', progress=50)),
        httpx.Response(200, json=completed())])
    download = respx.get(f'{BASE}/media/download/7/').respond(content=b'\x01\x02\x03')
    result = tc.run('resize', file=b'img', params={'width': 4})
    assert (result.filename, result.mime_type, result.file_size, result.text) == ('out.png', 'image/png', 3, None)
    assert [c.args[0] for c in no_sleep.call_args_list] == [1.0, 1.5]
    assert result.content() == b'\x01\x02\x03'
    assert result.save(tmp_path) == tmp_path / 'out.png'
    assert (tmp_path / 'out.png').read_bytes() == b'\x01\x02\x03'
    assert download.call_count == 1  # cached
    assert download.calls[0].request.headers['authorization'] == 'Bearer k'


@respx.mock
def test_run_inline_text(tc):
    respx.post(f'{BASE}/api/v1/tools/count_words/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').respond(json=completed(text='Words: 2', mime_type='text/plain'))
    assert tc.run('count_words', text='a b').text == 'Words: 2'


@respx.mock
def test_run_failed(tc):
    respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').respond(json=task('failed', error='boom'))
    with pytest.raises(ToolError) as exc:
        tc.run('resize', file=b'x')
    assert exc.value.task.error == 'boom'


@respx.mock
def test_wait_timeout(tc):
    respx.get(f'{BASE}/api/v1/tasks/t1').respond(json=task('running'))
    with mock.patch('toolcloud._client.time.monotonic', side_effect=[0, 0, 10]):
        with pytest.raises(TaskTimeout) as exc:
            tc.tasks.wait('t1', timeout=5)
    assert exc.value.task.status == 'running'
    assert isinstance(exc.value, TimeoutError)


# ── errors / retries ──

@pytest.mark.parametrize('status,code,cls', [
    (400, 'VALIDATION_ERROR', ValidationError), (413, 'FILE_TOO_LARGE', ValidationError),
    (401, 'UNAUTHORIZED', AuthError), (402, 'INSUFFICIENT_CREDITS', InsufficientCreditsError),
    (404, 'NOT_FOUND', NotFoundError), (500, 'INTERNAL_ERROR', ServerError)])
@respx.mock
def test_error_mapping(status, code, cls):
    respx.get(f'{BASE}/api/v1/tools/x').respond(status, json={'success': False, 'error': 'nope', 'error_code': code})
    with pytest.raises(cls) as exc:
        ToolCloud(api_key='k', base_url=BASE, max_retries=0).tools.get('x')
    assert (exc.value.status_code, exc.value.error_code, exc.value.message) == (status, code, 'nope')


@respx.mock
def test_429_retried_with_retry_after_even_for_post(tc, no_sleep):
    route = respx.post(f'{BASE}/api/v1/tools/count_words/run').mock(side_effect=[
        httpx.Response(429, headers={'Retry-After': '2'}, json={'success': False, 'error': 'slow', 'error_code': 'RATE_LIMITED'}),
        httpx.Response(202, json={'success': True, 'task_id': 't1'})])
    assert tc.submit('count_words', text='a').id == 't1'
    assert route.call_count == 2
    assert no_sleep.call_args_list[0].args[0] == 2.0


@respx.mock
def test_429_exhausted():
    respx.get(f'{BASE}/api/v1/tools').respond(429, headers={'Retry-After': '7'}, json={'success': False, 'error': 'slow'})
    with pytest.raises(RateLimitError) as exc:
        ToolCloud(api_key='k', base_url=BASE, max_retries=0).tools.list()
    assert exc.value.retry_after == 7.0


@respx.mock
def test_get_retried_on_503_and_network_errors(tc):
    route = respx.get(f'{BASE}/api/v1/tools').mock(side_effect=[
        httpx.Response(503), httpx.ReadError('reset'), httpx.Response(200, json={'success': True, 'tools': []})])
    assert tc.tools.list() == []
    assert route.call_count == 3


@respx.mock
def test_post_not_retried_on_5xx_or_read_errors(tc):
    route = respx.post(f'{BASE}/api/v1/tools/count_words/run').respond(503, json={'success': False, 'error': 'x'})
    with pytest.raises(ServerError):
        tc.submit('count_words', text='a')
    assert route.call_count == 1
    route = respx.post(f'{BASE}/api/v1/tools/resize/run').mock(side_effect=httpx.ReadTimeout('slow'))
    with pytest.raises(ToolCloudError):
        tc.submit('resize', file=b'x')
    assert route.call_count == 1


@respx.mock
def test_post_retried_on_connect_error_with_rewound_file(tc, tmp_path):
    path = tmp_path / 'a.png'
    path.write_bytes(b'DATA')
    route = respx.post(f'{BASE}/api/v1/tools/resize/run').mock(side_effect=[
        httpx.ConnectError('refused'), httpx.Response(202, json={'success': True, 'task_id': 't1'})])
    tc.submit('resize', file=path)
    assert multipart_fields(route.calls[1].request)['file'] == [('a.png', b'DATA')]


# ── async ──

@respx.mock
async def test_async_run():
    respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').mock(side_effect=[
        httpx.Response(200, json=task('running')), httpx.Response(200, json=completed())])
    respx.get(f'{BASE}/media/download/7/').respond(content=b'xyz')
    with mock.patch('toolcloud._client.asyncio.sleep', new=mock.AsyncMock()):
        async with AsyncToolCloud(api_key='k', base_url=BASE) as tc:
            result = await tc.run('resize', file=b'img')
            assert await result.content() == b'xyz'
    assert result.filename == 'out.png'


# ── CLI ──

@respx.mock
def test_cli_run_saves_output(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('TOOLCLOUD_API_KEY', 'k')
    monkeypatch.setenv('TOOLCLOUD_BASE_URL', BASE)
    (tmp_path / 'in.png').write_bytes(b'I')
    route = respx.post(f'{BASE}/api/v1/tools/resize/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').respond(json=completed())
    respx.get(f'{BASE}/media/download/7/').respond(content=b'OUT')
    code = main(['run', 'resize', str(tmp_path / 'in.png'), '-p', 'width=40', '-p', 'label=big', '--params',
                 '{"height": 30}', '-o', str(tmp_path)])
    assert code == 0
    assert json.loads(multipart_fields(route.calls[0].request)['params'][0][1]) == {'height': 30, 'width': 40, 'label': 'big'}
    assert (tmp_path / 'out.png').read_bytes() == b'OUT'
    assert str(tmp_path / 'out.png') in capsys.readouterr().out


@respx.mock
def test_cli_prints_text_and_errors(monkeypatch, capsys):
    monkeypatch.setenv('TOOLCLOUD_API_KEY', 'k')
    monkeypatch.setenv('TOOLCLOUD_BASE_URL', BASE)
    respx.post(f'{BASE}/api/v1/tools/count_words/run').respond(202, json={'success': True, 'task_id': 't1'})
    respx.get(f'{BASE}/api/v1/tasks/t1').respond(json=completed(text='Words: 2'))
    assert main(['run', 'count_words', '--text', 'a b']) == 0
    assert 'Words: 2' in capsys.readouterr().out
    respx.get(f'{BASE}/api/v1/me').respond(401, json={'success': False, 'error': 'Invalid API key'})
    assert main(['account']) == 1
    assert 'Invalid API key' in capsys.readouterr().err
