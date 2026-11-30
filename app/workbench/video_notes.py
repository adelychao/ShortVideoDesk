"""Compose one immutable, local 视频资料.md from reviewed task artifacts."""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .steps.reconcile_transcript import count_copy_words


def extract_review_copy(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.strip() == "## 校对文案"), None)
    if start is None:
        raise ValueError("人工校对稿缺少‘校对文案’章节。")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = [line for line in lines[start + 1:end] if not line.strip().startswith("字数：")]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    if len(body) == 1 and body[0].strip() == "（未取得语音转写文本）":
        return ""
    return "\n".join(body)


def extract_ocr_section(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.strip() == "## 画面文字证据（OCR）"), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = lines[start + 1:end]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body)


def render_initial_video_notes(
    *,
    comments_markdown: str,
    archive_metadata: dict[str, Any],
    comment_analysis_markdown: str,
    comments_filename: str | None = None,
    comment_analysis_filename: str | None = None,
) -> bytes:
    related_files = [
        ("评论资料", comments_filename),
        ("评论精选与摘要", comment_analysis_filename),
    ]
    if comments_markdown and not comments_filename:
        related_files[0] = ("评论资料", None)
    if comment_analysis_markdown and not comment_analysis_filename:
        related_files[1] = ("评论精选与摘要", None)
    lines = _render_video_overview(
        title=archive_metadata.get("title"),
        platform=archive_metadata.get("platform"),
        author=archive_metadata.get("author"),
        published_at=archive_metadata.get("published_at"),
        source_id=archive_metadata.get("source_id"),
        source_url=archive_metadata.get("source_url"),
        description=archive_metadata.get("description"),
        duration=archive_metadata.get("duration_seconds"),
        width=archive_metadata.get("width"),
        height=archive_metadata.get("height"),
        related_files=related_files,
    )
    return "\n".join(lines).encode("utf-8")


def render_video_notes(
    *,
    title: str | None,
    platform: str | None,
    source_id: str | None,
    source_url: str,
    author: str | None,
    published_at: str | None,
    archived_at: str | None,
    transcript_markdown: str,
    transcript_artifact_id: str,
    source_artifact_ids: list[str],
    comments_markdown: str | None,
    created_at: datetime,
    archive_metadata: dict[str, Any] | None = None,
    comment_analysis_markdown: str | None = None,
    related_files: list[tuple[str, str | None]] | None = None,
) -> tuple[bytes, int]:
    copy = extract_review_copy(transcript_markdown)
    word_count = count_copy_words(copy)
    archive_metadata = archive_metadata or {}
    title_from_metadata = archive_metadata.get("title")
    description = archive_metadata.get("description")
    lines = _render_video_overview(
        title=title or title_from_metadata or source_id,
        platform=platform or archive_metadata.get("platform"),
        author=author or archive_metadata.get("author"),
        published_at=published_at or archive_metadata.get("published_at"),
        source_id=source_id or archive_metadata.get("source_id"),
        source_url=source_url or archive_metadata.get("source_url"),
        description=description,
        duration=archive_metadata.get("duration_seconds"),
        width=archive_metadata.get("width"),
        height=archive_metadata.get("height"),
        created_at=created_at,
        archived_at=archived_at,
        related_files=_related_files_with_fallbacks(
            related_files,
            has_comments=bool(comments_markdown),
            has_comment_analysis=bool(comment_analysis_markdown),
        ),
    )
    return "\n".join(lines).encode("utf-8"), word_count


def _render_video_overview(
    *,
    title: object,
    platform: object,
    author: object,
    published_at: object,
    source_id: object,
    source_url: object,
    description: object,
    duration: object,
    width: object,
    height: object,
    related_files: list[tuple[str, str | None]],
    created_at: datetime | None = None,
    archived_at: str | None = None,
) -> list[str]:
    safe_title = _plain(title if isinstance(title, str) else "未命名素材")
    summary, points, chapters = _description_sections(description, title)
    lines = [f"# {safe_title} · 视频速览", "", "## 作品信息", ""]
    for label, value in (
        ("平台", platform),
        ("作者", author),
        ("发布时间", published_at),
        ("时长", _duration_text(duration)),
        (
            "分辨率",
            f"{width}×{height}"
            if type(width) is int and type(height) is int and width > 0 and height > 0
            else None,
        ),
        ("作品 ID", source_id),
        ("来源", source_url),
    ):
        if isinstance(value, str) and value.strip():
            lines.append(f"- {label}：{_plain(value.strip())}")
    if archived_at:
        lines.append(f"- 归档时间：{_plain(archived_at)}")
    if created_at:
        lines.append(f"- 资料生成时间：{created_at.astimezone().isoformat(timespec='seconds')}")

    lines.extend(["", "## 一句话概括", "", summary or "（平台未提供视频简介。）"])
    lines.extend(["", "## 内容要点", ""])
    lines.extend([f"- {_plain(point)}" for point in points] or ["（平台简介未提供更多要点。）"])
    lines.extend(["", "## 关键时间点", ""])
    if chapters:
        lines.extend(["| 时间 | 内容 |", "| --- | --- |"])
        lines.extend(f"| {time} | {_plain(label)} |" for time, label in chapters)
    else:
        lines.append("（平台未提供时间点导航。）")

    lines.extend(["", "## 相关资料", ""])
    rendered_files = _render_related_files(related_files)
    lines.extend(rendered_files or ["（当前没有可链接的相关资料。）"])
    lines.append("")
    return lines


def _description_sections(description: object, title: object) -> tuple[str, list[str], list[tuple[str, str]]]:
    if not isinstance(description, str):
        return "", [], []
    normalized = " ".join(description.replace("\r", " ").replace("\n", " ").split())
    description_body, navigation_marker, navigation_text = normalized.partition("内容导航")
    description_body = re.sub(r"(?<!\w)#[^\s#]+", "", description_body).strip()
    if isinstance(title, str) and description_body.startswith(title):
        title_suffix = description_body[len(title):]
        if not title_suffix or title_suffix[0] in " ：:，,。":
            description_body = title_suffix.lstrip(" ：:，,。")
    sentences = [part.strip() for part in re.split(r"(?<=[。！？.!?])\s*", description_body) if part.strip()]
    summary = sentences[0] if sentences else description_body
    chapters = _parse_navigation(navigation_text) if navigation_marker else []
    return summary, sentences[1:6], chapters


def _parse_navigation(value: str) -> list[tuple[str, str]]:
    navigation = re.sub(r"(?<!\w)#[^\s#]+", "", value).strip()
    pattern = re.compile(
        r"(?<!\d)(\d{1,2}:\d{2}(?::\d{2})?)\s*(.*?)(?=\d{1,2}:\d{2}(?::\d{2})?(?:\s|$)|$)"
    )
    chapters = []
    for match in pattern.finditer(navigation):
        label = " ".join(match.group(2).split()).strip(" ，,。；;")
        if label:
            chapters.append((match.group(1), label))
    return chapters


def _duration_text(value: object) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        total_seconds = int(value)
        minutes, seconds = divmod(total_seconds, 60)
        return f"{minutes}:{seconds:02d}"
    return None


def _render_related_files(files: list[tuple[str, str | None]]) -> list[str]:
    lines = []
    for label, filename in files:
        if filename:
            safe_filename = Path(filename).name.replace(">", "%3E").replace("<", "%3C")
            lines.append(f"- {label}：[打开文件](<{safe_filename}>)")
        elif label:
            lines.append(f"- {label}：已单独归档")
    return lines


def _related_files_with_fallbacks(
    files: list[tuple[str, str | None]] | None,
    *,
    has_comments: bool,
    has_comment_analysis: bool,
) -> list[tuple[str, str | None]]:
    result = list(files or [])
    existing_labels = {label for label, _ in result}
    if has_comments and "评论资料" not in existing_labels:
        result.append(("评论资料", None))
    if has_comment_analysis and "评论精选与摘要" not in existing_labels:
        result.append(("评论精选与摘要", None))
    return result


def _plain(value: str) -> str:
    escaped = html.escape(value.replace("\x00", "").replace("\r", " ").replace("\n", " "), quote=False)
    return re.sub(r"([\\`*_{}\[\]#+|>])", r"\\\1", escaped)[:2000]


__all__ = ["extract_ocr_section", "extract_review_copy", "render_video_notes"]
