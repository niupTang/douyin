from unittest.mock import Mock

import pytest
from flask import Flask

from backend_app.modules.script_generation.routes import create_script_generation_blueprint


@pytest.fixture
def studio():
    runtime = Mock()
    app = Flask(__name__)
    app.register_blueprint(create_script_generation_blueprint(Mock(), lambda: runtime))
    return app.test_client(), runtime


def test_recommendations_pair_each_script_with_its_reason(studio):
    client, runtime = studio
    runtime.run_structured.return_value = {
        key: {"script": key, "reason": f"修改依据 {key}"}
        for key in ("concise", "opening", "conversational")
    }
    response = client.post("/script-generation/recommendations", json={"source": "我的原稿", "requirements": "短句"})
    assert response.status_code == 200
    drafts = response.json["data"]
    assert [d["title"] for d in drafts] == ["自然口语版", "开头吸引版", "精简重点版"]
    assert all(d["reason"] == f"修改依据 {d['script']}" for d in drafts)
    agent, prompt, _ = runtime.run_structured.call_args.args
    assert agent == "scriptGeneration" and "我的原稿" in prompt and "短句" in prompt


def test_empty_source_never_calls_model(studio):
    client, runtime = studio
    assert client.post("/script-generation/recommendations", json={"source": "  "}).status_code == 400
    runtime.run_structured.assert_not_called()


def test_missing_draft_is_retryable_error(studio):
    client, runtime = studio
    runtime.run_structured.return_value = {"opening": {"script": "第一句", "reason": "吸引听众"}}
    response = client.post("/script-generation/recommendations", json={"source": "原稿"})
    assert response.status_code == 502 and response.json["data"] is None
