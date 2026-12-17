"""The live screen on the real desktop: the test window changes while a pretend model is thinking."""

import asyncio
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.cancel import CancelToken
from groundjump.core.engine import Engine
from groundjump.core.events import Events
from groundjump.core.worker import Worker
from groundjump.demo.window import DemoWindow
from groundjump.models.mock import ScriptedModel
from groundjump.platform.windows.backend import WindowsPlatform


@pytest.mark.desktop
async def test_a_button_that_appears_while_the_model_thinks_is_told():
    with DemoWindow(background=True) as window:
        somebody = Worker(WindowsPlatform(pin=window.hwnd))  # presses a button as if it were the user
        await somebody.start()
        slow = " " * 400 + '{"do":"click","id":1}'  # five seconds until the first action
        model = ScriptedModel([slow, '{"do":"done"}'], delay=0.05, chunk=4)
        engine = Engine(WindowsPlatform(pin=window.hwnd), model, Events())
        await engine.start()
        try:
            engine.submit("make it heavy")
            async with asyncio.timeout(5):
                while not model.requests:
                    await asyncio.sleep(0.01)
            await asyncio.sleep(0.5)  # it follows the window by now
            before = await somebody.run(somebody.platform.snapshot)
            assert not any(e.name == "Next" for e in before.elements)
            start = next(e for e in before.elements if e.name == "Start next")
            pressed = asyncio.get_running_loop().time()
            await somebody.run(somebody.platform.click, start, "left", CancelToken())
            async with asyncio.timeout(3):
                while len(model.requests) < 2:
                    await asyncio.sleep(0.005)
            took = asyncio.get_running_loop().time() - pressed
            await asyncio.wait_for(engine.wait(), 5)
            assert took < 1.5, took  # long before the first answer would have come
            assert '"Next" appeared' in model.requests[1].user
            print(f"told after {took * 1000:.0f} ms")
        finally:
            await engine.close()
            await somebody.close()
