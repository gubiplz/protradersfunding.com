"""The vendored klinecharts is patched so dragging the price / time axis scales like
TradingView (widget-local coordinates, not page coordinates). An upgrade of the library
that drops the patch must fail here instead of silently bringing back the page-dependent scaling."""
from pathlib import Path

LIB = (Path(__file__).resolve().parent.parent / "static" / "lib" / "klinecharts.min.js").read_text()


def test_axis_drag_uses_widget_local_coordinates():
    assert "this._yAxisStartScaleDistance=e.y," in LIB
    assert "this._xAxisStartScaleDistance=e.x" in LIB
    assert "e.pageY/this._yAxisStartScaleDistance" not in LIB
    assert "this._xAxisStartScaleDistance/e.pageX" not in LIB
    assert "PTF patch (axis drag scaling)" in LIB
