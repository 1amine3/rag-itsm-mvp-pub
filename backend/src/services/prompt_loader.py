from pathlib import Path
import yaml
from jinja2 import Template, StrictUndefined

_PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"
_cache: dict = {}


def load_prompt(name: str, **kwargs) -> str:
    """Load a YAML prompt template by name and render it with Jinja2.

    Raises KeyError if the file is missing.
    Raises jinja2.UndefinedError if a required variable is not provided.
    """
    if name not in _cache:
        path = _PROMPTS_DIR / f"{name}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        _cache[name] = data["template"]
    return Template(_cache[name], undefined=StrictUndefined).render(**kwargs)
