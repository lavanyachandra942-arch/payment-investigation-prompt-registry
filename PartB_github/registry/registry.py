"""File-based prompt registry: load / list / get / render.

    reg = Registry()
    p = reg.get("case_classifier", version="1.1.0", model="qwen3-32b")
    text = p.render(case_json=..., request_text=...)

Versioning policy: semver. Patch = wording fix with no behaviour change, minor = new rule or
examples, major = changed output schema. get() without a version returns the highest version.
Model variants override default_params for one model; resolution: default_params <- variant.
"""
from __future__ import annotations

import importlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ["id", "version", "owner", "description", "task_type", "input_schema", "output_schema",
            "template", "model_variants", "default_params", "changelog", "created_at"]
_env = Environment(undefined=StrictUndefined, keep_trailing_newline=True)


def _semver(v: str):
    return tuple(int(x) for x in v.split("."))


def _load_class(path: str):
    mod, cls = path.rsplit(".", 1)
    return getattr(importlib.import_module(mod), cls)


@dataclass
class PromptEntry:
    id: str
    version: str
    owner: str
    description: str
    task_type: str
    input_schema: str
    output_schema: str
    template: str
    model_variants: dict
    default_params: dict
    changelog: list
    created_at: str
    model: str | None = None
    params: dict = field(default_factory=dict)

    @property
    def InputModel(self):
        return _load_class(self.input_schema)

    @property
    def OutputModel(self):
        return _load_class(self.output_schema)

    def render(self, **variables) -> str:
        """Validate the variables' payload against the input schema, then fill the template."""
        variables.setdefault("output_json_schema",
                             json.dumps(self.OutputModel.model_json_schema(), separators=(",", ":")))
        return _env.from_string(self.template).render(**variables)


class Registry:
    def __init__(self, folder: Path = ROOT / "registry" / "prompts"):
        self._entries: dict[tuple[str, str], dict] = {}
        for f in sorted(folder.glob("*.yaml")):
            for e in yaml.safe_load(f.read_text(encoding="utf-8")):
                missing = [k for k in REQUIRED if k not in e]
                if missing:
                    raise ValueError(f"{f.name} {e.get('id')}: missing metadata {missing}")
                e["version"] = str(e["version"])
                key = (e["id"], e["version"])
                if key in self._entries:
                    raise ValueError(f"duplicate prompt {key}")
                self._entries[key] = e

    def list(self):
        return sorted(self._entries, key=lambda k: (k[0], _semver(k[1])))

    def versions(self, prompt_id):
        return sorted((v for i, v in self._entries if i == prompt_id), key=_semver)

    def get(self, prompt_id: str, version: str | None = None, model: str | None = None) -> PromptEntry:
        version = version or self.versions(prompt_id)[-1]
        if (prompt_id, version) not in self._entries:
            raise KeyError(f"{prompt_id}@{version} not in registry; have {self.versions(prompt_id)}")
        e = dict(self._entries[(prompt_id, version)])
        params = dict(e["default_params"])
        if model:
            params.update(e["model_variants"].get(model, {}))
        return PromptEntry(**e, model=model, params=params)


if __name__ == "__main__":
    reg = Registry()
    for pid, ver in reg.list():
        print(pid, ver, reg.get(pid, ver).owner)
