"""Export a GUI spec as runnable Python code.

The generated module contains a ``create_ui()`` function returning the root
widget and a dict of widgets by id, plus a ``__main__`` block so the file can
be executed directly to preview the UI.
"""

from __future__ import annotations

import keyword
import re
from typing import Any

from .registry import constructor_kwargs, get_widget_type, layout_kwargs
from .spec import UISpecNode

__all__ = ["export_python"]

_HEADER = '''"""GUI setup created with the arcade GUI editor (arcade.gui.experimental.editor).

Run this file directly to preview the UI, or import ``create_ui`` and add the
returned root widget to your own UIManager / UIView.
"""

import arcade
from arcade import gui


def create_ui() -> tuple[gui.UIWidget, dict[str, gui.UIWidget]]:
    """Build the UI and return ``(root_widget, widgets_by_id)``."""
    widgets: dict[str, gui.UIWidget] = {}

'''

_FOOTER = """
    return {root_var}, widgets


if __name__ == "__main__":
    window = arcade.Window(title="UI Preview", resizable=True)
    view = gui.UIView()
    root, widgets = create_ui()
    view.add_widget(root)
    window.show_view(view)
    arcade.run()
"""


def _format_value(value: Any) -> str:
    if isinstance(value, list):  # colors are stored as lists in specs
        return repr(tuple(value))
    return repr(value)


def _format_kwargs(kwargs: dict[str, Any]) -> str:
    return ", ".join(f"{name}={_format_value(value)}" for name, value in kwargs.items())


def _snake_case(name: str) -> str:
    name = name.removeprefix("UI")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class _VarNames:
    def __init__(self):
        self._used: set[str] = set()
        self._counters: dict[str, int] = {}

    def for_node(self, spec: UISpecNode) -> str:
        if spec.id and spec.id.isidentifier() and not keyword.iskeyword(spec.id):
            if spec.id not in self._used:
                self._used.add(spec.id)
                return spec.id
        base = _snake_case(spec.type)
        while True:
            self._counters[base] = self._counters.get(base, 0) + 1
            candidate = f"{base}_{self._counters[base]}"
            if candidate not in self._used:
                self._used.add(candidate)
                return candidate


def _emit_node(spec: UISpecNode, names: _VarNames, lines: list[str]) -> str:
    widget_type = get_widget_type(spec.type)
    var = names.for_node(spec)

    kwargs = constructor_kwargs(widget_type, spec)
    # constructor_kwargs converts colors to Color instances for building,
    # keep the raw spec values for readable generated code
    for prop in widget_type.props:
        if prop.kind == "color" and prop.name in kwargs and kwargs[prop.name] is not None:
            kwargs[prop.name] = list(spec.props[prop.name])

    lines.append(f"{var} = gui.{spec.type}({_format_kwargs(kwargs)})")
    if spec.id:
        lines.append(f"widgets[{spec.id!r}] = {var}")

    for child in spec.children:
        child_var = _emit_node(child, names, lines)
        add_kwargs = layout_kwargs(widget_type, child, spec)
        # skip values matching the add() defaults for less noisy code
        defaults = {prop.name: prop.default for prop in widget_type.add_params}
        add_kwargs = {
            name: value for name, value in add_kwargs.items() if value != defaults.get(name)
        }
        if add_kwargs:
            lines.append(f"{var}.add({child_var}, {_format_kwargs(add_kwargs)})")
        else:
            lines.append(f"{var}.add({child_var})")
    return var


def export_python(spec: UISpecNode) -> str:
    """Generate Python source code which builds the given spec tree."""
    lines: list[str] = []
    root_var = _emit_node(spec, _VarNames(), lines)
    body = "\n".join(f"    {line}" for line in lines)
    return _HEADER + body + "\n" + _FOOTER.format(root_var=root_var)
