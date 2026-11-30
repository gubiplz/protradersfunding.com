"""Trade history on the /trade chart: every trade the list shows has its marker.

A cap of 60 per market left the oldest rows of a busy Trade BOT market (the list holds the
last 100) off the chart on every interval, so a click on such a row centred an empty chart."""
import re
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "static" / "js" / "terminal.js").read_text()


def test_draw_trades_has_no_cap_below_the_list():
    body = JS[JS.index("function drawTrades("):JS.index("function drawIn(")]
    hist = re.search(r"const hist = [^\n]+", body).group(0)
    assert "S.st.history" in hist
    assert ".slice(" not in hist
