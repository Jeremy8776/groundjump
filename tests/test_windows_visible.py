"""Reading only what is on screen. The `desktop` test opens a page of its own in Edge, off screen, in an empty profile."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.platform.windows import visible, win32

TREE = {"root": ["bar", "page"], "bar": ["Back"], "page": ["p1", "gone", "p2"], "p1": ["One", "link"], "p2": ["Two", "off"], "off": ["-Far", "Moved back"]}


def children(node):
    if node == "gone":
        raise OSError
    return TREE.get(node, [])


def walk(most=100, clock=lambda: 0.0, root="root"):
    return visible.walk(root, children, lambda n: n != "off" and n[0] != "-", lambda n: n[0].isupper(), most, (OSError,), clock)


def test_reading_order_and_a_part_that_went_away():
    assert walk() == (["Back", "One", "Two"], False)  # with a gap it does not look for more
    assert walk(root="p2") == (["Two", "Moved back"], True)
    assert walk(root="p1") == (["One"], True)


def test_it_ends_at_the_limit_in_number_and_in_time():
    assert walk(most=2) == (["Back", "One"], False)
    ticks = iter(range(100))
    found, whole = walk(clock=lambda: next(ticks))
    assert len(found) < 3 and not whole


def test_rows_of_a_long_list_that_do_not_show_are_not_opened(monkeypatch):
    opened = []
    rows = [f"-{n}" for n in range(500)]
    monkeypatch.setitem(TREE, "long", [*rows, "Here", "off"])
    monkeypatch.setattr(sys.modules[__name__], "children", lambda n: opened.append(n) or TREE.get(n, []))
    assert walk(root="long") == (["Here"], True) and opened == ["long", "Here"]


def test_a_window_that_cannot_be_read_is_an_error():
    with pytest.raises(OSError):
        walk(root="gone")


EDGE = [Path(rf"C:\{folder}\Microsoft\Edge\Application\msedge.exe") for folder in ("Program Files (x86)", "Program Files")]
ODD = """<button>plain</button><div style="height:0"><button style="position:absolute;top:60px">in zero height</button></div>
<div style="width:0;height:0"><p style="white-space:nowrap">over the edge of zero</p></div>
<div style="display:contents"><button>in contents</button></div>
<div style="position:absolute;top:-5000px;height:10px"><button style="position:fixed;top:200px;left:5px">fixed</button></div>
<div style="transform:translateX(-3000px);width:100px"><button style="position:relative;left:3000px;top:40px">carousel</button></div>
<div style="position:absolute;top:-5000px;height:10px"><p style="position:absolute;top:5250px">far from its parent</p></div>
<label style="position:absolute;left:-9999px">hidden<input></label><iframe srcdoc="<button>in frame</button>" height=60></iframe>"""
CHAT = (
    "<div id=c style='height:500px;overflow:auto'>"
    + "".join(f"<section><div>{''.join(f'<p>Line {i}.{j} <a href=#>link</a> <code>x</code></p>' for j in range(20))}</div></section>" for i in range(200))
    + "</div><textarea>write</textarea><script>c.scrollTop=1e9</script>"
)


@pytest.mark.desktop
@pytest.mark.parametrize("page", [ODD, CHAT], ids=["odd", "chat"])
def test_the_same_elements_as_one_full_read(page, tmp_path, request):
    from groundjump.platform.windows.uia import U, Uia, finish

    edge = next((path for path in EDGE if path.exists()), None)
    if edge is None:
        pytest.skip("Edge is not installed")
    win32.make_dpi_aware()
    title = f"Groundjump {request.node.name}"
    file = tmp_path / "page.html"
    file.write_text(f"<meta charset=utf-8><title>{title}</title>{page}", encoding="utf-8")
    quiet = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=4)  # shown, not brought to the front
    subprocess.Popen([
        str(edge), f"--user-data-dir={tmp_path / 'profile'}", "--no-first-run", "--window-position=-4000,-4000", "--window-size=1000,800",
        "--disable-features=CalculateNativeWinOcclusion", "--force-renderer-accessibility", f"--app={file.as_uri()}",
    ], startupinfo=quiet)  # fmt: skip
    hwnd, deadline = 0, time.monotonic() + 15
    while not hwnd and time.monotonic() < deadline:
        time.sleep(0.1)
        hwnd = next((h for h in win32.top_level() if win32.title_of(h).startswith(title)), 0)
    assert hwnd, "the page did not open"
    try:
        time.sleep(3)
        uia = Uia()
        uia.auto.TransactionTimeout = 30_000
        found = uia.auto.ElementFromHandle(hwnd).FindAllBuildCache(U.TreeScope_Descendants, uia._wanted, uia.cache)
        full, _ = finish(uia.convert_all(found), found.Length, 1, 250)
        started = time.perf_counter()
        quick, cut = uia.window_elements(hwnd, 1, 250)
        took = time.perf_counter() - started
        assert win32.shows_web(hwnd) and not cut and len(full) > 8
        assert [(e.id, e.role, e.name, e.value, e.rect, e.actions) for e in quick] == [(e.id, e.role, e.name, e.value, e.rect, e.actions) for e in full]
        assert took < 1
    finally:
        win32.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, only to the window opened here
        time.sleep(1.5)  # the profile can be removed once it has ended
