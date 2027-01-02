"""Used by setup_vps.ps1 with AAI's own Python.

    use_model.py HOME MODEL RAM_GB VRAM_GB    make MODEL (as Ollama knows it) the model of AAI
    use_model.py HOME --ask                   one question through AAI's own gateway"""
import json
import sys
from pathlib import Path

from aai.config import load_settings


def context(ram: int, vram: int) -> int:
    return 32768 if ram >= 30 or vram >= 15 else 16384 if ram >= 12 else 8192


def use(home: Path, model: str, ram: int, vram: int) -> None:
    file = home / "config" / "aai.json"
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    llm = data["llm"] = load_settings(home).data["llm"]
    coder = next((m for m in llm["models"] if m["id"] == "coder"), None)
    if coder is None:
        print("This AAI has its own model settings; they are kept.")
        return
    coder |= {"model": model, "context_window": context(ram, vram), "native_tools": model.startswith("gpt-oss")}
    file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    load_settings(home)  # stops here when the settings are not valid
    print(f"Model of AAI: {model}, context {coder['context_window']}")


def ask(home: Path) -> None:
    from aai.llm.adapters import ChatMessage, ChatRequest
    from aai.llm.gateway import Gateway
    got = Gateway(load_settings(home).data["llm"]).chat("default", ChatRequest(
        messages=[ChatMessage(role="user", content="Answer with one word: what is the capital of France?")], max_tokens=300))
    if not got.content.strip():
        raise SystemExit("The model sent an empty answer.")
    print("Answer: " + got.content.strip()[:200])


if __name__ == "__main__":
    if sys.argv[2] == "--ask":
        ask(Path(sys.argv[1]))
    else:
        use(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
