from app import catalog

WORKFLOW_MD = """# Kling 3.0 — Pro · Text to video API

> Pro · Text to video with Kling 3.0: request parameters, examples and response handling.

**Endpoint:** `POST https://api.higgsfield.ai/kling-video/v3.0/pro/text-to-video`

**Endpoint ID:** `kling-video/v3.0/pro/text-to-video`

## Usage notes

* Always include a non-empty top-level prompt.
* Native audio uses sound: on or off and defaults to on.

## Input schema

> [accordion] Complete JSON schema
>
> ```json theme={"theme":{"light":"github-light","dark":"github-dark"}}
> {
>   "type": "object",
>   "properties": {
>     "prompt": {"type": "string", "title": "Prompt"},
>     "duration": {"type": "integer", "default": 5, "minimum": 3, "maximum": 15}
>   }
> }
> ```

## Response
"""


def test_parse_workflow():
    wf = catalog.parse_workflow(WORKFLOW_MD, "https://docs.higgsfield.ai/docs/models/kling-3/pro-text-to-video.md",
                                "kling-3", "Kling 3.0", "video")
    assert wf is not None
    assert wf.endpoint_id == "kling-video/v3.0/pro/text-to-video"
    assert wf.title == "Kling 3.0 — Pro · Text to video"
    assert wf.input_schema["properties"]["duration"]["maximum"] == 15
    assert wf.usage_notes[0].startswith("Always include")
    assert wf.docs_url.endswith("/pro-text-to-video")


def test_links():
    text = ("[Kling 3.0](https://docs.higgsfield.ai/docs/models/kling-3.md) "
            "[Pro](https://docs.higgsfield.ai/docs/models/kling-3/pro-text-to-video.md) "
            "[Other](https://docs.higgsfield.ai/docs/models/wan-2-6/t2v.md)")
    assert catalog.family_links(text) == ["https://docs.higgsfield.ai/docs/models/kling-3.md"]
    assert catalog.workflow_links(text, "kling-3") == ["https://docs.higgsfield.ai/docs/models/kling-3/pro-text-to-video.md"]
