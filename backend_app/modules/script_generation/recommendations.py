import json


STYLES = {"conversational": "自然口语版", "opening": "开头吸引版", "concise": "精简重点版"}


def generate_recommendations(runtime, source, requirements):
    draft_schema = {
        "type": "object",
        "properties": {"script": {"type": "string"}, "reason": {"type": "string"}},
        "required": ["script", "reason"],
        "additionalProperties": False,
    }
    schema = {
        "type": "object",
        "properties": {key: draft_schema for key in STYLES},
        "required": list(STYLES),
        "additionalProperties": False,
    }
    prompt = (
        "基于用户原文撰写三篇可直接朗读的完整中文口播稿。保留事实、数字与核心观点，"
        "不要虚构案例或经历。兼顾用户的修改要求。conversational 用日常说话的语气，"
        "opening 把原文最能引起听众兴趣的内容放到开头，concise 删去重复并突出重点。"
        "每版的 script 只含口播正文。reason 用一到两句指出该版针对原文的具体改动及表达效果。"
        "以下 JSON 是待编辑的素材和偏好。\n"
        + json.dumps({"原文": source, "修改要求": requirements}, ensure_ascii=False)
    )
    result = runtime.run_structured("scriptGeneration", prompt, schema)
    drafts = []
    for key, title in STYLES.items():
        draft = result.get(key) if isinstance(result, dict) else None
        if not isinstance(draft, dict) or not all(
            isinstance(draft.get(field), str) and draft[field].strip() for field in ("script", "reason")
        ):
            raise ValueError("模型返回的推荐稿或推荐原因不完整，请重新生成")
        drafts.append({"title": title, "script": draft["script"].strip(), "reason": draft["reason"].strip()})
    return drafts
