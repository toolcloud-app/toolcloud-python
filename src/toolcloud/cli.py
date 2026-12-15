"""``toolcloud`` command line: list tools, run one, check credits."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

from . import ToolCloud, ToolCloudError


def _param(item: str) -> tuple:
    if '=' not in item:
        raise argparse.ArgumentTypeError(f'expected key=value, got {item!r}')
    key, value = item.split('=', 1)
    try:
        return key, json.loads(value)
    except ValueError:
        return key, value


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog='toolcloud', description='Run Tool Cloud tools from the command line.')
    parser.add_argument('--api-key', help='API key (default: TOOLCLOUD_API_KEY)')
    parser.add_argument('--base-url', help='API base URL (default: TOOLCLOUD_BASE_URL or https://www.tool-cloud.com)')
    sub = parser.add_subparsers(dest='command', required=True)

    tools = sub.add_parser('tools', help='list or search tools')
    tools.add_argument('query', nargs='?', help='words to search for, e.g. "png webp"')
    tools.add_argument('--category', help='image, video, audio, vector, text or general')

    info = sub.add_parser('tool', help="show one tool's options")
    info.add_argument('name')

    run = sub.add_parser('run', help='run a tool and save the result')
    run.add_argument('tool')
    run.add_argument('files', nargs='*', help='input file(s)')
    run.add_argument('--text', help='input text (text tools)')
    run.add_argument('--url', action='append', default=[], help='input file URL (repeatable)')
    run.add_argument('-p', '--param', action='append', default=[], type=_param, metavar='KEY=VALUE',
                     help='tool option; values are parsed as JSON when possible (repeatable)')
    run.add_argument('--params', type=json.loads, default={}, help='tool options as a JSON object')
    run.add_argument('-o', '--output', help='output file or directory (default: current directory)')
    run.add_argument('--timeout', type=float, default=300)

    sub.add_parser('account', help='show remaining credits')
    args = parser.parse_args(argv)

    try:
        with ToolCloud(api_key=args.api_key, base_url=args.base_url) as tc:
            if args.command == 'tools':
                for t in tc.tools.list(category=args.category, query=args.query):
                    print(f'{t.name:34} {t.category:8} {t.cost:>3} cr  {t.input:5}  {t.display_name}')
            elif args.command == 'tool':
                t = tc.tools.get(args.name)
                print(json.dumps(t.raw, indent=2))
            elif args.command == 'account':
                a = tc.account()
                print(f'{a.username}: {a.credits:g} credits + {a.free_credits:g} free')
            else:
                params: Dict[str, Any] = {**args.params, **dict(args.param)}
                inputs: Dict[str, Any] = {'params': params, 'text': args.text}
                if len(args.files) == 1 and not args.url:
                    inputs['file'] = args.files[0]
                elif args.files:
                    inputs['files'] = args.files
                if len(args.url) == 1:
                    inputs['file_url'] = args.url[0]
                elif args.url:
                    inputs['file_urls'] = args.url
                result = tc.run(args.tool, timeout=args.timeout, **inputs)
                if result.text is not None and not args.output:
                    print(result.text)
                else:
                    print(result.save(args.output))
    except ToolCloudError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
