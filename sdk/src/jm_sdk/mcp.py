"""Launch the hosted JM MCP server through the SDK package."""
from __future__ import annotations

import runpy


def main() -> None:
    """Run ``jm_hosted.mcp_server`` using the current Python environment."""
    runpy.run_module("jm_hosted.mcp_server", run_name="__main__")


if __name__ == "__main__":
    main()

