"""Chart settings on /trade (right click → Settings…, as in TradingView).

Static checks: the dialog the script needs is in the template, the menu opens it, every
field in the tab schema has a default (or is one of the values with its own key), and
closing the dialog any way other than Ok puts the old look back."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "js" / "terminal.js").read_text()
HTML = (ROOT / "templates" / "trade.html").read_text()
CSS = (ROOT / "static" / "css" / "terminal.css").read_text()

# Values the dialog edits that keep their own storage key (the toolbar edits them too).
OWN_KEYS = {"ctype", "tz", "trTrades"}


def _defaults():
    blok = re.search(r"const CS_DEF = \{(.*?)\};", JS, re.S).group(1)
    return set(re.findall(r"(\w+):", blok))


def _schema_keys():
    blok = re.search(r"const CS_TABS = \[(.*?)\n  \];", JS, re.S).group(1)
    keys = set(re.findall(r"\bk: '(\w+)'", blok)) | set(re.findall(r"\bs: '(\w+)'", blok))
    for c in re.findall(r"\bc: \[([^\]]*)\]", blok):
        keys |= set(re.findall(r"'(\w+)'", c))
    return keys


def test_dialog_markup_matches_the_script():
    for el in ("tChartSet", "tCsTabs", "tCsPane", "tCsOk", "tCsCancel", "tCsReset", "tCsX", "tChartSetBtn"):
        assert f'id="{el}"' in HTML, el
    assert 'role="tablist"' in HTML and 'role="tabpanel"' in HTML
    assert ".t-cset" in CSS and ".t-cpop" in CSS


def test_right_click_menu_opens_settings():
    assert "btn('settings', GEAR + 'Settings…')" in JS
    assert "else if (a === 'settings') openChartSettings();" in JS


def test_every_field_has_a_default():
    defaults, keys = _defaults(), _schema_keys()
    assert keys - defaults - OWN_KEYS == set()
    # a colour field without a theme colour would show an empty swatch
    colour = set(re.findall(r"'(\w+)'", "".join(re.findall(r"\bc: \[([^\]]*)\]", JS))))
    colour |= set(re.findall(r"t: 'clr', k: '(\w+)'", JS))
    theme = set(re.findall(r"(\w+): '--", re.search(r"const CS_THEME = \{(.*?)\};", JS, re.S).group(1)))
    assert colour - theme == set()


def test_saved_only_on_ok_and_reverted_otherwise():
    assert "const CS_KEY = 'pf_term_chart';" in JS
    assert "if (md.onclose) md.onclose();" in JS                      # Esc, backdrop, Cancel, ×
    assert "csDlg.onclose = () => { csPop.hidden = true; if (csSnap) csApply(csSnap);" in JS
    assert "$('tCsOk').onclick = () => { ls.set(CS_KEY, JSON.stringify(CS)); csSnap = null; closeModal(); };" in JS


def test_chart_styles_read_the_settings():
    styles = re.search(r"function chartStyles\(\) \{(.*?)\n  \}\n", JS, re.S).group(1)
    for k in ("upBody", "gridColor", "crossStyle", "lastLine", "hiLo", "stOhlc", "prevClose"):
        assert k in styles, k
