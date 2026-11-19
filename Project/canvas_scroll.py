"""Mouse wheel bindings scoped to each canvas, including precision wheels."""
def bind_mousewheel(canvas, horizontal=False, on_scroll=None):
    remainder = {False: 0.0, True: 0.0}

    def scroll(event):
        sideways = bool(event.state & 0x0001)
        axis = not sideways if horizontal else sideways
        number = getattr(event, "num", None)
        if number in (4, 5):
            steps = -3 if number == 4 else 3
        else:
            delta = event.delta
            if canvas.tk.call("tk", "windowingsystem") == "aqua":
                amount = -delta
            else:
                amount = -delta / 120 * 3
            remainder[axis] += amount
            steps = int(remainder[axis])
            remainder[axis] -= steps
        if steps:
            if on_scroll:
                on_scroll()
            (canvas.xview_scroll if axis else canvas.yview_scroll)(steps, "units")
        return "break"

    for sequence in ("<MouseWheel>", "<Shift-MouseWheel>", "<Button-4>",
                     "<Button-5>", "<Shift-Button-4>", "<Shift-Button-5>"):
        canvas.bind(sequence, scroll)
