"""Shared figure helper for the ICML figures (2026-12-15)."""


def left_titles(fig):
    """Start each left-aligned panel title where the panel's labels start (tick labels, axis label), not at its axis
    line. Call after the layout is final, just before saving."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    for ax in fig.axes:
        t = ax._left_title  # the Text that set_title(..., loc="left") fills
        box = ax.yaxis.get_tightbbox(r)
        if t.get_text() and box is not None and ax.bbox.width:
            t.set_x(min(0.0, (box.x0 - ax.bbox.x0) / ax.bbox.width))
