"""Registry of the things an MCP server exposes: tools, resources and prompts.

A tool is a JSON-Schema-described function the model may call. A resource is
read-only context addressed by URI. A prompt is a reusable, parameterised
message template the user can pick from the client UI.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

if TYPE_CHECKING:
    from legacy_bridge.protocol.session import CallContext


class ToolError(Exception):
    """An expected failure the model should see (and may recover from).

    Raised by tool handlers. Reported as a successful JSON-RPC response with
    ``isError: true`` so the model can read the message and try again.
    """


ToolHandler = Callable[[dict[str, Any], "CallContext"], Any]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: ToolHandler
    title: str | None = None
    annotations: dict[str, Any] | None = None
    _validator: Draft202012Validator = field(init=False, repr=False)

    def __post_init__(self) -> None:
        Draft202012Validator.check_schema(self.input_schema)
        self._validator = Draft202012Validator(self.input_schema)

    def validation_errors(self, arguments: dict[str, Any]) -> list[str]:
        errors = sorted(self._validator.iter_errors(arguments), key=lambda e: list(e.path))
        out = []
        for err in errors:
            where = ".".join(str(p) for p in err.path) or "(root)"
            out.append(f"{where}: {err.message}")
        return out

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.title:
            out["title"] = self.title
        if self.annotations:
            out["annotations"] = self.annotations
        return out


@dataclass
class Resource:
    uri: str
    name: str
    description: str
    mime_type: str
    reader: Callable[[CallContext], str]

    def describe(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


@dataclass
class PromptArgument:
    name: str
    description: str
    required: bool = False

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "required": self.required}


@dataclass
class Prompt:
    name: str
    description: str
    arguments: list[PromptArgument]
    render: Callable[[dict[str, str]], str]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "arguments": [a.describe() for a in self.arguments],
        }


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._resources: dict[str, Resource] = {}
        self._prompts: dict[str, Prompt] = {}

    # tools
    def add_tool(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool
        return tool

    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def get_tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    # resources
    def add_resource(self, resource: Resource) -> Resource:
        if resource.uri in self._resources:
            raise ValueError(f"Duplicate resource uri: {resource.uri}")
        self._resources[resource.uri] = resource
        return resource

    def resources(self) -> list[Resource]:
        return list(self._resources.values())

    def get_resource(self, uri: str) -> Resource | None:
        return self._resources.get(uri)

    # prompts
    def add_prompt(self, prompt: Prompt) -> Prompt:
        if prompt.name in self._prompts:
            raise ValueError(f"Duplicate prompt name: {prompt.name}")
        self._prompts[prompt.name] = prompt
        return prompt

    def prompts(self) -> list[Prompt]:
        return list(self._prompts.values())

    def get_prompt(self, name: str) -> Prompt | None:
        return self._prompts.get(name)
