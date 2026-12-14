from flask import Blueprint, abort, jsonify, request, send_file, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from .store import COVERS, MEDIA_TYPES, PREVIEW_NAME, read_record, registry, valid_id

TICKET_AGE_SECONDS = 7200


def create_codex_video_blueprint(base_dir, key):
    blueprint = Blueprint("codex_video_projects", __name__)
    root = registry(base_dir)
    signer = URLSafeTimedSerializer(key, salt="codex-video-projects-media")

    def present(project_id, record):
        data = dict(record["version"])
        kinds = ["video", "cover", "subtitle", "subtitleTrack"]
        if (root / project_id / data["id"] / PREVIEW_NAME).is_file():
            kinds.append("preview")
        for kind in kinds:
            ticket = signer.dumps([project_id, data["id"], kind])
            data[f"{kind}Url"] = url_for(".media", ticket=ticket)
        return data

    @blueprint.get("/video-projects")
    def list_projects():
        items = []
        if root.is_dir():
            for project in root.iterdir():
                if not valid_id(project.name) or not project.is_dir() or project.is_symlink():
                    continue
                versions = []
                for version in project.iterdir():
                    if valid_id(version.name) and version.is_dir():
                        record = read_record(version)
                        if record:
                            versions.append(record)
                if not versions:
                    continue
                versions.sort(key=lambda x: (x["version"]["createdAt"], x["version"]["id"]), reverse=True)
                items.append({
                    **versions[0]["project"],
                    "versions": [present(project.name, version) for version in versions],
                })
        items.sort(key=lambda item: item["versions"][0]["createdAt"], reverse=True)
        return jsonify({"code": 200, "data": {"items": items}})

    # Browsers request native video and track URLs without a bearer header.
    # The application publicly routes /assets, so this endpoint gates every file by a scoped ticket.
    @blueprint.get("/assets/codex-video/<ticket>")
    def media(ticket):
        try:
            project_id, version_id, kind = signer.loads(ticket, max_age=TICKET_AGE_SECONDS)
        except (BadData, ValueError, TypeError):
            abort(404)
        if not valid_id(project_id) or not valid_id(version_id):
            abort(404)
        project = root / project_id
        directory = project / version_id
        if project.is_symlink():
            abort(404)
        record = read_record(directory)
        if not record:
            abort(404)
        name = PREVIEW_NAME if kind == "preview" else record["files"].get(kind)
        if not isinstance(name, str) or name != name.split("/")[-1] or "\\" in name:
            abort(404)
        path = directory / name
        media_type = COVERS.get(path.suffix) if kind == "cover" else MEDIA_TYPES.get(kind)
        if not media_type or path.is_symlink() or not path.is_file():
            abort(404)
        response = send_file(path, mimetype=media_type, conditional=True,
                             as_attachment=kind == "subtitle",
                             download_name=f"{record['project']['title']}.srt" if kind == "subtitle" else name)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return blueprint
