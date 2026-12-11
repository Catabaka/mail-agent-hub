"""Packaged desktop / built-in MCP worker entry point."""
import multiprocessing
import runpy
import sys


def main() -> int:
    multiprocessing.freeze_support()
    if len(sys.argv) > 1 and sys.argv[1] == "-m":
        allowed = {"mcp_servers.file_archiver", "mcp_servers.calendar_ics", "mcp_servers.mail_tools"}
        if len(sys.argv) != 3 or sys.argv[2] not in allowed:
            raise SystemExit("Only bundled MCP modules are supported. Use an external Python for custom servers.")
        module = sys.argv[2]
        sys.argv = [module]
        runpy.run_module(module, run_name="__main__")
        return 0
    from desktop.app import main as desktop_main
    return desktop_main()


if __name__ == "__main__":
    raise SystemExit(main())
