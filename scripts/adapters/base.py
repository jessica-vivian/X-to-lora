"""自媒体平台适配器统一接口。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AuthorCard:
    platform: str
    platform_name: str
    author_id: str          # 平台内稳定 ID（抖音为 sec_uid）
    platform_id: str        # 对外平台号（抖音号）
    nickname: str
    profile_url: str
    avatar_url: str = ""
    bio: str = ""
    work_count: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "platform_name": self.platform_name,
            "author_id": self.author_id,
            "platform_id": self.platform_id,
            "nickname": self.nickname,
            "profile_url": self.profile_url,
            "avatar_url": self.avatar_url,
            "bio": self.bio,
            "work_count": self.work_count,
            **({"extra": self.extra} if self.extra else {}),
        }


@dataclass
class Work:
    work_id: str
    url: str
    desc: str = ""
    create_time: int | None = None
    publish_time: str | None = None
    kind: str = "unknown"  # video | image | unknown
    image_urls: list[str] = field(default_factory=list)
    video_urls: list[str] = field(default_factory=list)
    cover_urls: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "url": self.url,
            "desc": self.desc,
            "create_time": self.create_time,
            "publish_time": self.publish_time,
            "kind": self.kind,
            "image_count": len(self.image_urls),
            "video_url_count": len(self.video_urls),
        }


@dataclass
class MediaResult:
    source_type: str  # original | screenshot | failed
    files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


class BaseAdapter:
    platform = "base"
    platform_name = "Base"

    def detect(self, url: str) -> bool:
        raise NotImplementedError

    def resolve_author(self, url: str) -> AuthorCard:
        raise NotImplementedError

    def list_works(
        self,
        author: AuthorCard,
        *,
        limit: int,
        since=None,
        until=None,
        include_unknown_date: bool = False,
        max_works: int | None = None,
    ) -> tuple[list[Work], dict[str, Any]]:
        raise NotImplementedError

    def fetch_media(self, work: Work, out_dir: str | Path, **kwargs: Any) -> MediaResult:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False