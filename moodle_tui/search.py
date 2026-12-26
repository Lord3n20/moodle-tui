"""`/`: in der fokussierten Liste bzw. im Kursbaum zum nächsten Treffer springen."""

from . import ui


def _text(cells):
    return " ".join(run[0] for cell in cells for run in cell).lower()


def find_next(widget, query, start):
    """Springt ab Position start (umlaufend) zum ersten Treffer; im Baum auch in zugeklappte Äste."""
    query = query.lower()
    if isinstance(widget, ui.Tree):
        def walk(node):
            for child in node.children:
                yield child
                yield from walk(child)
        items = list(walk(widget.root))
        texts = ["" if n.data.get("kind") == "placeholder" else _text([n.label]) for n in items]
    else:
        items = range(len(widget.rows))
        texts = [_text(row) for row in widget.rows]
    for offset in range(len(items)):
        i = (start + offset) % len(items)
        if query and query in texts[i]:
            if isinstance(widget, ui.Tree):
                widget.move_cursor(items[i])
            else:
                widget.move_to(i)
            return True
    return False


def position(widget):
    """Cursorposition in der Reihenfolge, in der find_next zählt."""
    if not isinstance(widget, ui.Tree):
        return widget.cursor
    order = []

    def walk(node):
        for child in node.children:
            order.append(child)
            walk(child)
    walk(widget.root)
    node = widget.cursor_node
    return order.index(node) if node in order else 0


class SearchScreen(ui.Screen):
    """Eingabezeile unten; springt beim Tippen mit. Enter: bleiben, Esc: zurück."""
    modal = True
    bindings = [("escape", "Abbrechen", "cancel")]

    def __init__(self, owner, widget):
        self.owner, self.widget = owner, widget

    def mount(self):
        self.input = ui.Input(self.accept, "Suchen …")
        self.focus = self.input
        self.origin = position(self.widget)
        self.found = True

    def focusables(self):
        return [self.input]

    def draw(self, win, h, w):
        ui.put(win, h - 1, 0, " " * w, 0)
        self.cursor_pos = self.input.draw(win, h - 1, 1, 1, w - 2)
        if not self.found:
            ui.put(win, h - 1, max(w - 16, 0), "kein Treffer", ui.attr("e"))

    def key(self, k):
        before = self.input.text
        super().key(k)
        if self.input.text != before:
            self.found = not self.input.text or find_next(self.widget, self.input.text, self.origin)

    def click(self, y, x, button):
        pass

    def accept(self, text):
        self.owner.query = text
        self.app.pop()

    def cancel(self):
        self._restore()
        self.app.pop()

    def _restore(self):
        if isinstance(self.widget, ui.Tree):
            def walk(node):
                for child in node.children:
                    yield child
                    yield from walk(child)
            items = list(walk(self.widget.root))
            if self.origin < len(items):
                self.widget.move_cursor(items[self.origin])
        else:
            self.widget.move_to(self.origin)


class SearchMixin:
    query = ""

    def _search_target(self):
        """Die fokussierte Liste; im Textbereich die erste Liste des Bildschirms."""
        lists = [w for w in self.focusables() if isinstance(w, ui.ListView)]
        return self.focus if self.focus in lists else lists[0]

    def search(self):
        widget = self._search_target()
        self.focus = widget
        self.app.push(SearchScreen(self, widget))

    def search_next(self):
        widget = self._search_target()
        if self.query and not find_next(widget, self.query, position(widget) + 1):
            self.app.notify(f"Kein Treffer für „{self.query}“.")
