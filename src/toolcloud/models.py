"""Response models. Every model keeps the original JSON on ``raw``."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Tool:
    name: str
    display_name: str
    description: str
    category: str
    cost: float
    supported_formats: List[str]
    max_file_size: Optional[int]
    bulk_supported: bool
    input: str
    """What the tool takes: ``file``, ``files`` (2+), ``text`` or ``none`` (params only)."""
    extra_files: List[str]
    """Extra named file inputs, e.g. ``["watermark_file"]``."""
    parameters: Dict[str, Any]
    """JSON Schema for ``params``."""
    raw: Dict[str, Any] = field(repr=False)

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Tool":
        return cls(
            name=data['name'],
            display_name=data.get('display_name') or data['name'],
            description=data.get('description') or '',
            category=data.get('category') or '',
            cost=data.get('cost') or 0,
            supported_formats=list(data.get('supported_formats') or []),
            max_file_size=data.get('max_file_size'),
            bulk_supported=bool(data.get('bulk_supported')),
            input=data.get('input') or 'file',
            extra_files=list(data.get('extra_files') or []),
            parameters=data.get('parameters') or {'type': 'object', 'properties': {}, 'required': []},
            raw=data,
        )


@dataclass
class ResultInfo:
    download_id: Optional[int]
    filename: str
    file_size: Optional[int]
    mime_type: Optional[str]
    download_url: str
    expires_at: Optional[str]
    text: Optional[str]
    """Inline output when it is text/JSON and at most 1 MB."""

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "ResultInfo":
        return cls(
            download_id=data.get('download_id'),
            filename=data.get('filename') or '',
            file_size=data.get('file_size'),
            mime_type=data.get('mime_type'),
            download_url=data.get('download_url') or '',
            expires_at=data.get('expires_at'),
            text=data.get('text') if isinstance(data.get('text'), str) else None,
        )


@dataclass
class Task:
    id: str
    tool: Optional[str]
    status: str
    """``pending``, ``running``, ``completed``, ``failed`` or ``cancelled``."""
    progress: float
    error: Optional[str]
    created_at: Optional[str]
    started_at: Optional[str]
    completed_at: Optional[str]
    eta_seconds: Optional[int]
    result: Optional[ResultInfo]
    raw: Dict[str, Any] = field(repr=False)

    @property
    def done(self) -> bool:
        return self.status in ('completed', 'failed', 'cancelled')

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Task":
        result = data.get('result')
        return cls(
            id=data.get('id') or data.get('task_id') or '',
            tool=data.get('tool'),
            status=data.get('status') or 'pending',
            progress=data.get('progress') or 0,
            error=data.get('error'),
            created_at=data.get('created_at'),
            started_at=data.get('started_at'),
            completed_at=data.get('completed_at'),
            eta_seconds=data.get('eta_seconds'),
            result=ResultInfo.from_json(result) if isinstance(result, dict) else None,
            raw=data,
        )


@dataclass
class Account:
    username: str
    credits: float
    free_credits: float
    raw: Dict[str, Any] = field(repr=False)

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Account":
        return cls(username=data.get('username') or '', credits=float(data.get('credits') or 0),
                   free_credits=float(data.get('free_credits') or 0), raw=data)
