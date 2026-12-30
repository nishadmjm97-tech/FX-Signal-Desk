
"""Free alert channels: Telegram bot, Discord webhook. Always prints too."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request


def load_dotenv(path: str = ".env") -> None:
    """Load local environment variables without overwriting existing ones."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and v and k not in os.environ:
                    os.environ[k] = v
    except OSError:
        pass


load_dotenv()


def _post(url: str, payload: dict, timeout: int = 8):
    """Send an HTTP request and measure response time."""
    started = time.perf_counter()

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            elapsed = time.perf_counter() - started

            try:
                result = json.loads(body)
            except json.JSONDecodeError:
                result = {}

            if response.status == 200 and result.get("ok", True):
                return True, f"{elapsed:.2f}s"

            return False, f"Unexpected response: {body[:300]}"

    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            body = ""

        return False, f"HTTP {e.code} {body}"

    except Exception as e:
        return False, str(e)


def chat_ids(raw: str | None) -> list[str]:
    """Support one or multiple Telegram chat IDs."""
    return [
        c.strip()
        for c in (raw or "").replace(";", ",").split(",")
        if c.strip()
    ]


def send(text: str) -> None:
    """Send alerts to Telegram and Discord."""
    print(text, flush=True)

    tok = os.getenv("TELEGRAM_BOT_TOKEN")

    if tok:
        chats = chat_ids(os.getenv("TELEGRAM_CHAT_ID"))

        for chat in chats:
            ok, result = _post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                {"chat_id": chat, "text": text},
            )

            if ok:
                print(
                    f"[notify] Telegram delivered to chat {chat} "
                    f"in {result}",
                    flush=True,
                )
            else:
                print(
                    f"[notify] Telegram failed for chat {chat}: {result}",
                    flush=True,
                )

    hook = os.getenv("DISCORD_WEBHOOK_URL")

    if hook:
        ok, err = _post(hook, {"content": text[:1900]})

        if not ok:
            print(f"[notify] Discord failed: {err}", flush=True)


def telegram_test() -> bool:
    """Test Telegram configuration and delivery."""
    tok = os.getenv("TELEGRAM_BOT_TOKEN")
    chats = chat_ids(os.getenv("TELEGRAM_CHAT_ID"))

    if not tok:
        print(
            "PROBLEM: TELEGRAM_BOT_TOKEN is empty or missing. "
            "Add it in Settings > Secrets and variables > Actions."
        )
        return False

    if not chats:
        print(
            "PROBLEM: TELEGRAM_CHAT_ID is empty or missing. "
            "Add it in Settings > Secrets and variables > Actions."
        )
        return False

    good = True

    for chat in chats:
        ok, err = _post(
            f"https://api.telegram.org/bot{tok}/sendMessage",
            {
                "chat_id": chat,
                "text": (
                    "Hello from your forex bot. "
                    "If you can read this, Telegram alerts are working."
                ),
            },
        )

        if ok:
            print(f"SUCCESS: chat {chat} received the test request ({err}).")
            continue

        good = False
        hint = ""

        if "401" in err:
            hint = " The token is wrong: check BotFather."
        elif "400" in err and "chat not found" in err.lower():
            hint = " Check the chat ID and make sure the user started the bot."
        elif "403" in err:
            hint = " The bot may be blocked or not started."

        print(f"PROBLEM: Telegram refused chat {chat} ({err}).{hint}")

    return good
