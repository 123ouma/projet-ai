import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, field_validator

from .tool_config import TOOL_CONFIGS


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_tools: list[str]
    allowed_source_ids: list[str]

    @field_validator("allowed_tools")
    @classmethod
    def validate_tools(cls, values):
        if any(name not in TOOL_CONFIGS for name in values):
            raise ValueError("Unknown tool")

        if len(values) != len(set(values)):
            raise ValueError("Duplicate tools")

        return values

    @field_validator("allowed_source_ids")
    @classmethod
    def validate_sources(cls, values):
        if any(not v.strip() or len(v) > 256 for v in values):
            raise ValueError("Invalid source ID")

        if len(values) != len(set(values)):
            raise ValueError("Duplicate source IDs")

        return values


def default_config() -> AgentConfig:
    return AgentConfig(
        allowed_tools=[
            name for name, config in TOOL_CONFIGS.items()
            if config.enabled and config.kind == "READ"
        ],
        allowed_source_ids=[],
    )


class ConfigStore:

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> AgentConfig:
        try:
            content = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return default_config()

        return AgentConfig.model_validate_json(content)

    def save(self, config: AgentConfig) -> AgentConfig:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        temp_path = None

        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                delete=False,
            ) as temp:
                temp_path = Path(temp.name)
                temp.write(config.model_dump_json(indent=2))

            os.replace(temp_path, self.path)

        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

        return config


def get_config_store() -> ConfigStore:
    path = os.getenv(
        "SMARTCAMPUS_AGENT_CONFIG_PATH",
        str(Path.home() / ".smartcampus" / "agent-config.json"),
    )

    return ConfigStore(Path(path))
