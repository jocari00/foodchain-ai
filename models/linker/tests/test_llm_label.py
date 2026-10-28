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
