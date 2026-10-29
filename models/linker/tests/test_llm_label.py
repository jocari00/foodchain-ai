from models.linker.llm_label import parse, system_prompt


def test_parse_keeps_valid_ids_only():
    content = 'Sure! {"0": "cocoa", "1": "None", "2": "palm_oil", "3": " Sugar "}'
    assert parse(content, 5) == ["cocoa", "none", None, "sugar", None]
    assert parse("not json", 2) == [None, None]


def test_prompt_comes_from_the_taxonomy():
    prompt = system_prompt()
    for cid in ["cocoa", "coffee", "sugar", "wheat", "sunflower_oil"]:
        assert f"- {cid}:" in prompt
    assert "manteca de cacao" in prompt and "aceite vegetal" in prompt


def test_label_records_the_model_that_answered_each_batch(monkeypatch):
    from models.linker import llm_label
    replies = iter([{"content": '{"0": "cocoa", "1": "none"}', "model": "openai/gpt-oss-120b"},
                    {"content": '{"0": "sugar"}', "model": "gemini-3.5-flash-lite"}])
    monkeypatch.setattr(llm_label.llm, "chat", lambda messages: next(replies))
    labels, models = llm_label.label(["cacao", "agua", "azúcar"], batch=2, prompt="p")
    assert labels == ["cocoa", "none", "sugar"]
    assert models == ["openai/gpt-oss-120b", "openai/gpt-oss-120b", "gemini-3.5-flash-lite"]
