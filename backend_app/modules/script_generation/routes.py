from flask import Blueprint, jsonify, request
from .recommendations import generate_recommendations


def create_script_generation_blueprint(generate_identity_script, get_runtime):
    blueprint = Blueprint("script_generation", __name__)

    @blueprint.route('/script-generation/identity', methods=['POST'])
    def create_identity_script():
        try:
            payload = request.get_json(silent=True) or {}
            identity_profile = payload.get("identityProfile") or payload.get("identity_profile") or {}
            radar_result = payload.get("radarResult") or payload.get("radar_result") or {}
            benchmark_analysis = payload.get("benchmarkAnalysis") or payload.get("benchmark_analysis") or {}
            if not isinstance(identity_profile, dict) or not identity_profile:
                return jsonify({"code": 400, "msg": "请提供创作者身份资料", "data": None}), 400
            if not isinstance(radar_result, dict) or not radar_result:
                return jsonify({"code": 400, "msg": "请提供观点雷达结果", "data": None}), 400
            script = generate_identity_script(identity_profile, radar_result, benchmark_analysis)
            return jsonify({"code": 200, "msg": "success", "data": script}), 200
        except Exception as e:
            return jsonify({"code": 500, "msg": str(e), "data": None}), 500

    @blueprint.post('/script-generation/recommendations')
    def recommend_scripts():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"code": 400, "msg": "请提交原文案", "data": None}), 400
        source = payload.get("source")
        requirements = payload.get("requirements", "")
        if not isinstance(source, str) or not source.strip():
            return jsonify({"code": 400, "msg": "请先填写原文案", "data": None}), 400
        if not isinstance(requirements, str):
            return jsonify({"code": 400, "msg": "修改要求应为文本", "data": None}), 400
        try:
            drafts = generate_recommendations(get_runtime(), source.strip(), requirements.strip())
        except Exception as error:
            return jsonify({"code": 502, "msg": str(error), "data": None}), 502
        return jsonify({"code": 200, "msg": "success", "data": drafts})

    return blueprint
