import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
ENCODERS = {"openfilm", "ffmpeg", "other"}
COVERS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
TIMING = re.compile(r"^\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}$")
PREVIEW_NAME = "preview.webm"
MEDIA_TYPES = {"video": "video/mp4", "preview": "video/webm",
               "subtitle": "application/x-subrip", "subtitleTrack": "text/vtt"}


def registry(base_dir):
    return Path(base_dir) / "codex-video-projects"


def valid_id(value):
    return isinstance(value, str) and bool(IDENTIFIER.fullmatch(value))


def required_text(value, name, size):
    if not isinstance(value, str) or not value.strip() or len(value) > size:
        raise ValueError(f"{name} 必须是非空字段，最多 {size} 字符")
    return value.strip()


def _issues(raw_issues, duration):
    if not isinstance(raw_issues, list) or len(raw_issues) > 200:
        raise ValueError("剪辑问题必须是数组，最多 200 项")
    items = []
    ids = set()
    for issue in raw_issues:
        if not isinstance(issue, dict):
            raise ValueError("剪辑问题必须是对象")
        issue_id = issue.get("id")
        start, end = issue.get("startMs"), issue.get("endMs")
        if not valid_id(issue_id) or issue_id in ids:
            raise ValueError("剪辑问题 ID 无效或重复")
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= duration:
            raise ValueError(f"剪辑问题 {issue_id} 的时间超出成片范围")
        if issue.get("status") not in {"open", "resolved", "verified"}:
            raise ValueError(f"剪辑问题 {issue_id} 的状态无效")
        if issue.get("severity") not in {"blocking", "suggestion", "note"}:
            raise ValueError(f"剪辑问题 {issue_id} 的严重度无效")
        items.append({
            "id": issue_id,
            "startMs": start,
            "endMs": end,
            "title": required_text(issue.get("title"), "问题标题", 200),
            "description": required_text(issue.get("description"), "问题说明", 1200),
            "status": issue["status"],
            "severity": issue["severity"],
            "fixVersionLabel": str(issue.get("fixVersionLabel") or "")[:100],
        })
        ids.add(issue_id)
    return items


def subtitle_vtt(source):
    text = source.read_text(encoding="utf-8-sig").strip()
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        if len(lines) < 2 or not TIMING.fullmatch(lines[0].strip()):
            raise ValueError("字幕需要有效的 SRT 序号、时间和文本")
        cues.append("\n".join([lines[0].strip().replace(",", "."), *lines[1:]]))
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def read_record(directory):
    try:
        if directory.is_symlink() or (directory / "manifest.json").is_symlink():
            return None
        record = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (record["version"]["id"] == directory.name
                and record["project"]["id"] == directory.parent.name):
            return record
    except (OSError, TypeError, KeyError, ValueError):
        return None
    return None


def _video_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=20,
    )
    probe = json.loads(result.stdout)
    if not probe.get("streams") or probe["streams"][0]["codec_type"] != "video":
        raise ValueError("MP4 没有可播放的视频轨")
    duration = round(float(probe["format"]["duration"]) * 1000)
    if duration <= 0:
        raise ValueError("成片时长无效")
    return duration


def _asset(config, base, key, extensions):
    value = required_text(config.get(key), key, 4096)
    path = (base / value).resolve(strict=True)
    if not path.is_file() or not path.stat().st_size or path.suffix.lower() not in extensions:
        raise ValueError(f"{key} 类型无效，或文件为空")
    return path


def _digest(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()



def _ensure_preview(directory):
    destination = directory / PREVIEW_NAME
    if destination.is_file() and not destination.is_symlink():
        return
    with TemporaryDirectory(prefix=".preview-", dir=directory) as temp:
        preview = Path(temp) / PREVIEW_NAME
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(directory / "video.mp4"),
             "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=w='min(iw,640)':h=-2",
             "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6",
             "-row-mt", "1", "-crf", "33", "-b:v", "0", "-pix_fmt", "yuv420p",
             "-c:a", "libopus", "-b:a", "80k", str(preview)],
            check=True, capture_output=True, text=True, timeout=600,
        )
        os.replace(preview, destination)

def register_delivery(root, config_file, video, cover=None):
    """Copy verified media into an immutable project version with atomic publication."""
    config = json.loads(config_file.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("交付清单必须是 JSON 对象")
    project_id, version_id = config.get("projectId"), config.get("versionId")
    if not valid_id(project_id) or not valid_id(version_id):
        raise ValueError("项目和版本 ID 只接受小写字母、数字、下划线或连字符")
    engine = config.get("engine")
    if engine not in ENCODERS:
        raise ValueError("engine 必须是 openfilm、ffmpeg 或 other")
    video = video.resolve(strict=True)
    if not video.is_file() or video.suffix.lower() != ".mp4":
        raise ValueError("成片必须为 MP4")
    if cover is not None:
        config["cover"] = str(cover.resolve(strict=True))
    cover_path = _asset(config, config_file.parent, "cover", COVERS)
    subtitle = _asset(config, config_file.parent, "subtitle", {".srt"})
    if subtitle.stat().st_size > 2 * 1024 * 1024 or cover_path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("字幕或封面超出文件大小限制")
    duration = _video_duration(video)
    filenames = {"video": "video.mp4", "cover": f"cover{cover_path.suffix.lower()}",
                 "subtitle": "captions.srt", "subtitleTrack": "captions.vtt"}
    delivered = {"video": video, "cover": cover_path, "subtitle": subtitle}
    record = {
        "schemaVersion": 1,
        "project": {"id": project_id, "title": required_text(config.get("title"), "标题", 200)},
        "version": {
            "id": version_id,
            "label": required_text(config.get("versionLabel"), "版本名称", 120),
            "engine": engine,
            "createdAt": datetime.fromtimestamp(video.stat().st_mtime, timezone.utc).isoformat(),
            "durationMs": duration,
            "issues": _issues(config.get("issues", []), duration),
        },
        "files": filenames,
        "hashes": {kind: _digest(path) for kind, path in delivered.items()},
    }
    project_dir = root / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    if project_dir.is_symlink():
        raise ValueError("工作台项目目录不能是软链接")
    destination = project_dir / version_id

    def existing_result():
        existing = read_record(destination)
        if existing is None:
            raise ValueError(f"工作台已有无效版本 {version_id}，请使用新版本 ID")
        # A byte-for-byte repeat export is still the same version, even with a new file mtime.
        candidate = {**record, "version": {**record["version"], "createdAt": existing["version"]["createdAt"]}}
        if candidate != existing:
            raise ValueError(f"版本 {version_id} 已存在且内容不同，请为改动使用新版本 ID")
        _ensure_preview(destination)
        return "unchanged"

    if destination.exists() or destination.is_symlink():
        return existing_result()
    vtt = subtitle_vtt(subtitle)
    with TemporaryDirectory(prefix=".pending-", dir=project_dir) as staging:
        staged = Path(staging)
        for kind, path in delivered.items():
            copied = staged / filenames[kind]
            shutil.copyfile(path, copied)
            if _digest(copied) != record["hashes"][kind]:
                raise ValueError(f"{kind} 在同步期间发生了变化，未登记版本")
        _ensure_preview(staged)
        (staged / filenames["subtitleTrack"]).write_text(vtt, encoding="utf-8")
        (staged / "manifest.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            os.rename(staged, destination)
        except OSError as exc:
            if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                raise
            return existing_result()
    return "created"
