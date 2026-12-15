"""Native cutover guard; Workers enforce their gate before API dispatch."""
import sys

def website_cutover_frozen():
    if sys.platform=='emscripten':
        # Durable Object requests are gated by the pinned delta release state,
        # and the normal site visibility check. Native frontend files do not
        # exist in the private Worker bundle and must never be imported here.
        return False
    from .server import website_cutover_frozen as native_guard
    return native_guard()
