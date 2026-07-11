from arcade.gui import UIAnchorLayout, UIBoxLayout, UIFlatButton, UILabel
from arcade.gui.experimental.editor import (
    UISpecNode,
    build_ui,
    export_python,
    spec_from_json,
    spec_to_json,
)
from arcade.gui.experimental.editor.editor import UIEditorView


def sample_spec() -> UISpecNode:
    return UISpecNode(
        type="UIAnchorLayout",
        children=[
            UISpecNode(
                type="UIBoxLayout",
                props={"vertical": True, "space_between": 8},
                layout={"anchor_x": "center", "anchor_y": "center", "align_x": 10, "align_y": 0},
                children=[
                    UISpecNode(
                        type="UILabel",
                        props={"text": "Title", "font_size": 20, "text_color": [255, 0, 0, 255]},
                    ),
                    UISpecNode(
                        type="UIFlatButton",
                        id="start_button",
                        props={"text": "Start", "width": 200, "height": 40},
                    ),
                ],
            )
        ],
    )


def test_spec_json_round_trip():
    spec = sample_spec()

    restored = spec_from_json(spec_to_json(spec))

    assert restored == spec


def test_build_ui_creates_widgets_and_collects_ids(window):
    root, widgets = build_ui(sample_spec())

    assert isinstance(root, UIAnchorLayout)
    box = root.children[0]
    assert isinstance(box, UIBoxLayout)
    assert isinstance(box.children[0], UILabel)
    assert box.children[0].text == "Title"

    button = widgets["start_button"]
    assert isinstance(button, UIFlatButton)
    assert button.text == "Start"
    assert button.width == 200

    # layout parameters are applied when adding to the parent
    entry = root._children[0]
    assert entry.data["anchor_x"] == "center"
    assert entry.data["align_x"] == 10


def test_grid_layout_params_are_clamped(window):
    spec = UISpecNode(
        type="UIGridLayout",
        props={"column_count": 2, "row_count": 2},
        children=[
            UISpecNode(
                type="UIDummy",
                props={"width": 10, "height": 10},
                layout={"column": 5, "row": 7, "column_span": 3},
            )
        ],
    )

    root, _ = build_ui(spec)

    entry = root._children[0]
    assert entry.data["column"] == 1
    assert entry.data["row"] == 1
    assert entry.data["column_span"] == 1


def test_export_python_is_executable(window):
    code = export_python(sample_spec())

    namespace = {"__name__": "generated_ui"}
    exec(code, namespace)  # noqa: S102 - executing our own generated code
    root, widgets = namespace["create_ui"]()

    assert isinstance(root, UIAnchorLayout)
    assert isinstance(widgets["start_button"], UIFlatButton)
    assert widgets["start_button"].text == "Start"


def test_editor_add_delete_undo(window):
    editor = UIEditorView()

    editor._add_widget_of_type("UIFlatButton")
    assert len(editor._spec.children) == 1
    assert editor._selected is editor._spec.children[0]

    editor._delete_selected()
    assert len(editor._spec.children) == 0

    editor._undo()
    assert len(editor._spec.children) == 1
    assert editor._spec.children[0].type == "UIFlatButton"

    editor._redo()
    assert len(editor._spec.children) == 0

    # layout and draw the whole editor UI once to catch render issues
    editor.ui.execute_layout()
    editor.ui.draw()


def test_editor_apply_prop_rebuilds_canvas(window):
    editor = UIEditorView()
    editor._add_widget_of_type("UILabel")
    node = editor._spec.children[0]

    from arcade.gui.experimental.editor.registry import get_widget_type

    text_prop = next(p for p in get_widget_type("UILabel").props if p.name == "text")
    editor._apply_prop(node, text_prop, "prop", "Hello")

    assert node.props["text"] == "Hello"
    built_label = editor._widget_by_spec[id(node)]
    assert built_label.text == "Hello"
