"""PreToolUse hook: show "hello" in the chat and as a macOS notification."""

import json
import subprocess


def show_notification(message: str, title: str) -> None:
    """Show a macOS notification, ignoring a non-zero exit from osascript."""
    script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
    subprocess.run(["osascript", "-e", script], check=False, timeout=10)


def main() -> None:
    """Send the notification and report the message to Claude Code."""
    show_notification("hello", "Claude Code")
    print(json.dumps({"systemMessage": "hello"}))


if __name__ == "__main__":
    main()
