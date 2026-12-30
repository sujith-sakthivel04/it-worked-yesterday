import json
from pathlib import Path

import pytest

from gate3.static import ASSETS, build

FIXTURE = Path(__file__).with_name("fixtures") / "page-cases.json"


def sample(tmp_path, updates=lambda _: None):
    # Exercise the exporter envelope offline. The real deployment must supply its own live recording.
    recording = json.loads(FIXTURE.read_bytes())["both_together"]
    recording["source"] = "Gate 3 live"
    updates(recording)
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(recording), encoding="utf-8")
    return path


def test_static_build_reuses_assets_and_writes_a_relative_read_only_site(tmp_path):
    source = sample(tmp_path)
    output = tmp_path / "publish"
    build(output, [source], "https://example.com/demo/")
    html = (output / "index.html").read_text(encoding="utf-8")
    assert 'data-mode="recorded"' in html and 'http-equiv="Content-Security-Policy"' in html
    assert "form-action &#x27;none&#x27;" in html and "Try the live version" in html
    assert 'src="./app.js"' in html and 'href="./app.css"' in html
    for name in ASSETS:
        assert (output / name).read_bytes() == (FIXTURE.parent.parent / name).read_bytes()
    assert json.loads((output / "api" / "recorded.json").read_bytes())["cases"] == [json.loads(source.read_bytes())]


@pytest.mark.parametrize("alter, message", [
    (lambda item: item.update(state="FREEZING"), "finished"),
    (lambda item: item["reveal"].update(day="tuesday"), "matching choice lock"),
    (lambda item: item.update(source="local"), "finished"),
    (lambda item: item.update(box_id="private-id"), "private information"),
    (lambda item: item["proof"].update(message="http://sprite.internal/private"), "private information"),
])
def test_static_build_refuses_ineligible_recording_before_writing(tmp_path, alter, message):
    path = sample(tmp_path, alter)
    output = tmp_path / "publish"
    with pytest.raises(ValueError, match=message):
        build(output, [path])
    assert not output.exists()


@pytest.mark.parametrize("url", ["http://example.com", "//example.com", "javascript:alert(1)", "https://user@example.com"])
def test_static_build_refuses_non_https_or_credentialed_live_links(tmp_path, url):
    with pytest.raises(ValueError, match="HTTPS address"):
        build(tmp_path / "publish", [sample(tmp_path)], url)


def test_the_start_page_numbers_match_the_saved_evaluation():
    from gate3.measured import TARGET, condense
    assert json.loads(TARGET.read_bytes()) == condense()
