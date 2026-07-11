"""Launch the experimental visual GUI editor.

The editor is built with arcade GUI widgets itself and lets you compose GUI
setups interactively:

- add widgets from the palette and arrange them in layouts
- edit properties and layout parameters in the inspector
- drag widgets inside anchor layouts on the canvas
- save/load the setup as JSON and export it as Python code

Saved JSON files can be loaded in your game with
``arcade.gui.experimental.editor.load_ui()``.

If arcade and Python are properly installed, you can run this example with:
python -m arcade.examples.gui.exp_editor
"""

from arcade.gui.experimental.editor import main

if __name__ == "__main__":
    main()
