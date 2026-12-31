"""DIDL-Lite 元数据解析。

手机端推送时通常把歌曲信息以 DIDL-Lite 文档放在 ``CurrentURIMetaData``
里，本模块把它解析成界面可直接展示的字段。解析全程容错：缺失字段留空，
不会因畸形 XML 影响播放。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

DC_NS = "http://purl.org/dc/elements/1.1/"
UPNP_NS = "urn:schemas-upnp-org:metadata-1-0/upnp/"
DLNA_NS = "urn:schemas-dlna-org:metadata-1-0/"

ITEM_TAGS = {
    f"{{{UPNP_NS}}}audioItem",
    f"{{{UPNP_NS}}}musicTrack",
    f"{{{UPNP_NS}}}videoItem",
    f"{{{UPNP_NS}}}photo",
    "item",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


@dataclass
class MediaMetadata:
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    album_art: str = ""
    duration_seconds: float = 0.0
    mime: str = ""
    size: int = 0
    item_class: str = ""
    artist_role: str = ""
    original_url: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def has_any(self) -> bool:
        return bool(self.title or self.artist or self.album or self.album_art)


def _find_text(node: ET.Element, *names: str) -> str:
    """在直接子元素中按本地名查找文本。"""
    wanted = set(names)
    for child in node:
        if _local(child.tag) in wanted and child.text:
            return child.text.strip()
    return ""


def parse_iso8601_duration(value: str) -> float:
    """把 ``H:MM:SS`` / ``HH:MM:SS.mmm`` / ISO8601 ``PT1H2M3S`` 转成秒。"""
    if not value:
        return 0.0
    value = value.strip()
    if value.upper().startswith("PT"):
        hours = re.search(r"(\d+(?:\.\d+)?)H", value)
        minutes = re.search(r"(\d+(?:\.\d+)?)M", value)
        seconds = re.search(r"(\d+(?:\.\d+)?)S", value)
        return (
            (float(hours.group(1)) if hours else 0.0) * 3600
            + (float(minutes.group(1)) if minutes else 0.0) * 60
            + (float(seconds.group(1)) if seconds else 0.0)
        )
    parts = value.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return 0.0
    while len(nums) < 3:
        nums.insert(0, 0.0)
    if len(nums) > 3:
        return 0.0
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


def parse_didl(text: str | None) -> MediaMetadata:
    """解析 DIDL-Lite 字符串，返回第一个条目的元数据。"""
    meta = MediaMetadata()
    if not text or not text.strip():
        return meta
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        # 有些手机把 XML 作为普通文本编码两次，尽力提取文本标题。
        m = re.search(r"<dc:title[^>]*>(.*?)</dc:title>", text, re.S)
        if m:
            meta.title = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        return meta

    item = None
    for node in root.iter():
        if _local(node.tag) in ("item", "audioItem", "musicTrack", "videoItem"):
            item = node
            break
    if item is None:
        return meta

    meta.title = _find_text(item, "title")
    meta.artist = _find_text(item, "artist", "creator")
    meta.album = _find_text(item, "album")
    meta.genre = _find_text(item, "genre")
    meta.item_class = _find_text(item, "class")
    meta.original_url = _find_text(item, "originalTrackNumber")
    meta.album_art = _find_text(item, "albumArtURI")

    for child in item:
        local = _local(child.tag)
        if local == "res" and child.text:
            meta.mime = child.attrib.get("protocolInfo", "")
            try:
                meta.size = int(child.attrib.get("size", "0"))
            except ValueError:
                meta.size = 0
            meta.duration_seconds = parse_iso8601_duration(child.attrib.get("duration", ""))
            break

    for child in item:
        if _local(child.tag) == "artist" and child.attrib.get("role"):
            meta.artist_role = child.attrib["role"]
    return meta


def guess_mime(url: str) -> str:
    """按 URL 后缀推断 MIME 类型。"""
    from .constants import MEDIA_MIME_FALLBACKS

    path = url.split("?", 1)[0].split("#", 1)[0].lower()
    for ext, mime in MEDIA_MIME_FALLBACKS.items():
        if path.endswith(ext):
            return mime
    return "audio/mpeg"


def parse_upnp_class(value: str) -> str:
    """把 ``object.item.audioItem.musicTrack`` 简化为 ``音乐`` 之类的类别。"""
    low = (value or "").lower()
    if "musictrack" in low or "audioitem" in low:
        return "音乐"
    if "video" in low:
        return "视频"
    if "photo" in low or "image" in low:
        return "图片"
    if "playlist" in low:
        return "播放列表"
    return ""
