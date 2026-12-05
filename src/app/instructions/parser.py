from __future__ import annotations
import hashlib
import re
import yaml
from app.instructions.envelope import clamp_with_report
from app.instructions.schema import AgentParameters, ParsedInstruction, REQUIRED_SECTIONS

_SECTION_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def _split_front_matter(text: str) -> tuple[str, str]:
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise ValueError("YAML front matter required")
    parts = normalized.split("---\n", 2)
    if len(parts) < 3:
        raise ValueError("unclosed YAML front matter block")
    return parts[1], parts[2]


def _extract_sections(body: str) -> dict[str, str]:
    matches = list(_SECTION_RE.finditer(body))
    sections: dict[str, str] = {}
    for idx, match in enumerate(matches):
        name = match.group(1).strip().lower()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        sections[name] = body[start:end].strip()
    return sections


def parse_instruction(text: str, *, require_sections: bool = True) -> ParsedInstruction:
    front, body = _split_front_matter(text)
    try:
        raw = yaml.safe_load(front)
    except yaml.YAMLError as exc:
        raise ValueError(f"unsafe or invalid YAML front matter: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("YAML front matter must be a mapping")
    clamped_dict, adjustments = clamp_with_report(raw)
    params = AgentParameters.model_validate(clamped_dict)
    sections = _extract_sections(body)
    if require_sections:
        missing = [sec for sec in REQUIRED_SECTIONS if not sections.get(sec)]
        if missing:
            raise ValueError(f"missing required instruction sections: {', '.join(missing)}")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return ParsedInstruction(
        parameters=params,
        clamped=adjustments,
        sections=sections,
        body=body.strip(),
        content_hash=digest,
    )


def parse_parameters(text: str) -> AgentParameters:
    return parse_instruction(text, require_sections=False).parameters


def render_with_parameters(text: str, parameters: AgentParameters) -> str:
    _, body = _split_front_matter(text)
    front_yaml = yaml.safe_dump(parameters.model_dump(), sort_keys=False).strip()
    return f"---\n{front_yaml}\n---\n{body.lstrip()}"
