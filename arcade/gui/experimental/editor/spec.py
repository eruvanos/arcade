"""Serializable data model for GUI setups.

A GUI setup is described by a tree of :class:`UISpecNode`. Each node stores

- ``type``: the registered widget type name (e.g. ``"UIFlatButton"``)
- ``id``: an optional identifier, used to look up the widget at runtime
- ``props``: constructor properties (e.g. ``text``, ``width``)
- ``layout``: parameters passed to ``parent.add()`` (e.g. ``anchor_x``)
- ``children``: child nodes

Specs can be saved to and loaded from JSON files, built into real widget
trees (:func:`~arcade.gui.experimental.editor.build_ui`) or exported as
Python code (:func:`~arcade.gui.experimental.editor.export_python`).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "UISpecNode",
    "load_spec",
    "save_spec",
    "spec_from_json",
    "spec_to_json",
]

SPEC_FORMAT = "arcade-gui-spec"
SPEC_VERSION = 1


@dataclass
class UISpecNode:
    """A single widget entry within a serializable GUI setup."""

    type: str
    id: str | None = None
    props: dict[str, Any] = field(default_factory=dict)
    layout: dict[str, Any] = field(default_factory=dict)
    children: list[UISpecNode] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert this node (and its children) into plain dicts."""
        data: dict[str, Any] = {"type": self.type}
        if self.id:
            data["id"] = self.id
        if self.props:
            data["props"] = self.props
        if self.layout:
            data["layout"] = self.layout
        if self.children:
            data["children"] = [child.to_dict() for child in self.children]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UISpecNode:
        """Create a node tree from plain dicts."""
        return cls(
            type=data["type"],
            id=data.get("id"),
            props=dict(data.get("props", {})),
            layout=dict(data.get("layout", {})),
            children=[cls.from_dict(child) for child in data.get("children", [])],
        )

    def walk(self) -> Iterator[UISpecNode]:
        """Yield this node and all descendants (depth first)."""
        yield self
        for child in self.children:
            yield from child.walk()

    def walk_with_depth(self, depth: int = 0) -> Iterator[tuple[UISpecNode, int]]:
        """Yield ``(node, depth)`` for this node and all descendants."""
        yield self, depth
        for child in self.children:
            yield from child.walk_with_depth(depth + 1)

    def find_parent(self, node: UISpecNode) -> UISpecNode | None:
        """Return the parent of ``node`` within this tree, or None."""
        for candidate in self.walk():
            if node in candidate.children:
                return candidate
        return None

    def path_of(self, node: UISpecNode | None) -> list[int] | None:
        """Return the child-index path from this root to ``node``, or None."""
        if node is None:
            return None
        if node is self:
            return []
        for index, child in enumerate(self.children):
            sub_path = child.path_of(node)
            if sub_path is not None:
                return [index, *sub_path]
        return None

    def node_at(self, path: list[int] | None) -> UISpecNode | None:
        """Return the node at a child-index path, or None if invalid."""
        if path is None:
            return None
        node = self
        for index in path:
            if not 0 <= index < len(node.children):
                return None
            node = node.children[index]
        return node


def spec_to_json(spec: UISpecNode) -> str:
    """Serialize a spec tree to a JSON string."""
    document = {
        "format": SPEC_FORMAT,
        "version": SPEC_VERSION,
        "root": spec.to_dict(),
    }
    return json.dumps(document, indent=2)


def spec_from_json(text: str) -> UISpecNode:
    """Deserialize a spec tree from a JSON string."""
    document = json.loads(text)
    if document.get("format") != SPEC_FORMAT:
        raise ValueError(f"Not an {SPEC_FORMAT} document")
    return UISpecNode.from_dict(document["root"])


def save_spec(spec: UISpecNode, path: str | Path) -> None:
    """Save a spec tree as a JSON file."""
    Path(path).write_text(spec_to_json(spec), encoding="utf-8")


def load_spec(path: str | Path) -> UISpecNode:
    """Load a spec tree from a JSON file."""
    return spec_from_json(Path(path).read_text(encoding="utf-8"))
