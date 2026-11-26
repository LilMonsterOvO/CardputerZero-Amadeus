"""CLI & headless verification entry point for Amadeus Zero (cp0-amadeus)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import psutil

from cp0_amadeus import __version__
from cp0_amadeus.config import ConfigStore, deep_merge, mask_secret
from cp0_amadeus.memory.continuity import BrainContinuity
from cp0_amadeus.memory.prompt import BilingualStreamParser, BrainPrompt
from cp0_amadeus.memory.store import BrainStore
from cp0_amadeus.net.llm_client import LlmClient
from cp0_amadeus.net.route_check import check_endpoint
from cp0_amadeus.net.tts_client import enroll_qwen_voice


def _cmd_status(cfg: ConfigStore, store: BrainStore) -> int:
    rss = psutil.Process(os.getpid()).memory_info().rss / (1024.0 * 1024.0)
    payload = {
        "version": __version__,
        "config_path": str(cfg.config_path),
        "db_path": str(cfg.db_path),
        "readiness": cfg.readiness_summary(),
        "llm_key": mask_secret(cfg.effective_llm_api_key()),
        "qwen_key": mask_secret(str(cfg.get("tts", "qwen", "api_key", default=""))),
        "stt_key": mask_secret(str(cfg.get("stt", "api_key", default=""))),
        "stats": store.stats(),
        "continuity": BrainContinuity.load(store),
        "rss_mb": round(rss, 2),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_doctor(cfg: ConfigStore) -> int:
    targets = [
        ("llm", str(cfg.get("llm", "base_url", default=""))),
        ("fish", str(cfg.get("tts", "fish", "url", default=""))),
        ("qwen", str(cfg.get("tts", "qwen", "base_url", default=""))),
        ("stt", str(cfg.get("stt", "base_url", default=""))),
    ]
    out = []
    for name, url in targets:
        if not url:
            continue
        rep = check_endpoint(url, timeout=3.0)
        out.append(
            {
                "name": name,
                "url": rep.url,
                "dns_ok": rep.dns_ok,
                "tcp_ok": rep.tcp_ok,
                "tls_ok": rep.tls_ok,
                "summary": rep.summary,
            }
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_chat(cfg: ConfigStore, store: BrainStore, text: str) -> int:
    bilingual = bool(cfg.get("persona", "bilingual_lock", default=False))
    assembled = BrainPrompt.assemble(store, text, bilingual_lock=bilingual)
    client = LlmClient()
    parser = BilingualStreamParser(bilingual_lock=bilingual)
    res = client.stream_chat(
        base_url=str(cfg.get("llm", "base_url", default="")),
        api_key=cfg.effective_llm_api_key(),
        model=str(cfg.get("llm", "model", default="")),
        messages=assembled["messages"],
        user_text=text,
        thinking_mode=str(cfg.get("llm", "thinking_mode", default="auto")),
        on_delta=parser.feed,
    )
    if not res.ok:
        print(json.dumps({"ok": False, "error": res.error, "code": res.error_code}, ensure_ascii=False))
        return 1
    fin = parser.finish()
    store.append_turn("user", text, zh_text=text)
    store.append_turn("assistant", fin["raw"], zh_text=fin["zh"], emotion=fin["emotion"])
    BrainContinuity.observe(store, text, fin["zh"], mood_tag=fin["emotion"])
    print(
        json.dumps(
            {
                "ok": True,
                "zh": fin["zh"],
                "speech_text": fin["speech_text"],
                "emotion": fin["emotion"],
                "elapsed_ms": round(res.elapsed_ms, 1),
                "budget": assembled["budget"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_screenshots(out_dir: Path) -> int:
    import tempfile
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from cp0_amadeus.ui.app import AmadeusApp

    with tempfile.TemporaryDirectory() as tmp_cfg:
        app = AmadeusApp(config_dir=Path(tmp_cfg), screenshots_dir=out_dir, headless=True)
        try:
            app.cfg.set("llm", "provider", value="qwen", save=False)
            app.cfg.set("tts", "provider", value="qwen", save=False)
            app.cfg.set("stt", "provider", value="qwen", save=False)
            app.store.put_fact("user_name", "冈部伦太郎（LabMem 001）", always=True, since="2026-11")
            app.store.put_fact("lab_drink", "喜欢喝 Dr Pepper", always=False, keywords=["饮料", "可乐"])
            app.store.append_turn("user", "红莉栖，今天实验室还好吗？", zh_text="红莉栖，今天实验室还好吗？")
            app.store.append_turn(
                "assistant",
                "[EMO tsundere]別に普通よ。\n[ZH]也就那样吧，和平时差不多。别突然问这种让人摸不着头脑的问题行吗。[/ZH]",
                zh_text="也就那样吧，和平时差不多。别突然问这种让人摸不着头脑的问题行吗。",
                emotion="tsundere",
            )
            app.current_subtitle = "也就那样吧，和平时差不多。别突然问这种让人摸不着头脑的问题行吗。"
            app.portrait.set_emotion("tsundere")
            app.last_budget = BrainPrompt.assemble(app.store, "现在状态怎么样")["budget"]

            files = []
            for idx, mode in enumerate(("CALL", "CHAT", "MEM", "SLEEP", "SYS"), start=1):
                app.mode = mode
                p = app.save_screenshot(f"0{idx}_{mode.lower()}.png")
                files.append(str(p))

            app.mode = "CALL"
            app.ime.open("nihao", pinyin=True)
            app.ime.pinyin_buf = "nihao"
            files.append(str(app.save_screenshot("01b_call_ime.png")))
            app.ime.close()

            # English UI screenshots
            app.set_ui_language("en")
            app.mode = "CALL"
            app.current_subtitle = "Same as always at the lab. Why ask something so obvious out of nowhere?"
            files.append(str(app.save_screenshot("01_call_en.png")))
            app.mode = "SYS"
            files.append(str(app.save_screenshot("05_sys_en.png")))

            print(json.dumps({"ok": True, "screenshots": files}, ensure_ascii=False, indent=2))
        finally:
            app.shutdown()
    return 0


def _cmd_set_config(cfg: ConfigStore, args: argparse.Namespace) -> int:
    if getattr(args, "json_stdin", False):
        raw = sys.stdin.read()
        if raw.strip():
            patch = json.loads(raw)
            if not isinstance(patch, dict):
                print(json.dumps({"ok": False, "error": "JSON stdin 必须为对象"}, ensure_ascii=False))
                return 1
            preset_in = str(patch.pop("preset", "") or "").strip()
            if preset_in:
                cfg.apply_preset(preset_in, save=False)
            cfg.data = deep_merge(cfg.data, patch)

    if args.preset:
        cfg.apply_preset(args.preset, save=False)

    updates: list[tuple[tuple[str, ...], str | None]] = [
        (("llm", "provider"), args.llm_provider),
        (("llm", "base_url"), args.llm_base_url),
        (("llm", "model"), args.llm_model),
        (("llm", "api_key"), args.llm_key),
        (("tts", "provider"), args.tts_provider),
        (("tts", "qwen", "base_url"), args.qwen_tts_base_url),
        (("tts", "qwen", "model"), args.qwen_tts_model),
        (("tts", "qwen", "voice_id"), args.qwen_voice_id),
        (("tts", "qwen", "api_key"), args.qwen_key),
        (("tts", "fish", "api_key"), args.fish_key),
        (("tts", "fish", "voice_id"), args.fish_voice_id),
        (("stt", "provider"), args.stt_provider),
        (("stt", "base_url"), args.stt_base_url),
        (("stt", "model"), args.stt_model),
        (("stt", "api_key"), args.stt_key),
        (("stt", "qwen_base_url"), args.qwen_stt_base_url),
        (("stt", "qwen_model"), args.qwen_stt_model),
        (("persona", "language"), args.persona_lang),
    ]
    for path, val in updates:
        if val is not None:
            cfg.set(*path, value=val.strip(), save=False)

    if getattr(args, "speech_lang", None) == "zh":
        cfg.set("persona", "bilingual_lock", value=False, save=False)
    elif getattr(args, "speech_lang", None) == "ja-zh":
        cfg.set("persona", "bilingual_lock", value=True, save=False)

    if args.qwen_key and cfg.get("llm", "provider") == "qwen" and not str(cfg.get("llm", "api_key", default="")).strip():
        cfg.set("llm", "api_key", value=args.qwen_key.strip(), save=False)

    cfg.save()
    out = {
        "ok": True,
        "config_path": str(cfg.config_path),
        "readiness": cfg.readiness_summary(),
        "llm_provider": cfg.get("llm", "provider"),
        "llm_model": cfg.get("llm", "model"),
        "llm_key": mask_secret(cfg.effective_llm_api_key()),
        "qwen_tts_model": cfg.get("tts", "qwen", "model"),
        "qwen_voice_id": cfg.get("tts", "qwen", "voice_id"),
        "qwen_key": mask_secret(str(cfg.get("tts", "qwen", "api_key", default=""))),
        "stt_provider": cfg.get("stt", "provider"),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_clone_voice(cfg: ConfigStore, args: argparse.Namespace) -> int:
    api_key = (args.api_key or str(cfg.get("tts", "qwen", "api_key", default="")) or os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
    base_url = (args.base_url or str(cfg.get("tts", "qwen", "base_url", default="https://dashscope.aliyuncs.com/api/v1"))).strip()
    ok, voice_id, msg = enroll_qwen_voice(
        args.audio,
        preferred_name=args.name,
        target_model=args.target_model,
        base_url=base_url,
        api_key=api_key,
    )
    if ok and args.apply:
        cfg.set("tts", "provider", value="qwen", save=False)
        cfg.set("tts", "qwen", "model", value=args.target_model, save=False)
        cfg.set("tts", "qwen", "voice_id", value=voice_id, save=False)
        if api_key and not str(cfg.get("tts", "qwen", "api_key", default="")).strip():
            cfg.set("tts", "qwen", "api_key", value=api_key, save=False)
        cfg.save()
    print(json.dumps({"ok": ok, "voice_id": voice_id, "target_model": args.target_model, "message": msg, "applied": bool(ok and args.apply)}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cp0-amadeus", description="Amadeus Zero CardputerZero CLI")
    parser.add_argument("--config-dir", type=Path, default=None, help="Override config directory")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("ui", help="Launch 320x170 Amadeus UI")
    sub.add_parser("status", help="Show config readiness, memory stats & RSS")
    sub.add_parser("doctor", help="Run 3-stage DNS/TCP/TLS connectivity diagnostics")

    p_set = sub.add_parser("set-config", help="Update API keys, providers, presets, or import JSON via stdin")
    p_set.add_argument("--preset", choices=("qwen", "deepseek-qwen", "deepseek-fish"), default=None)
    p_set.add_argument("--json-stdin", action="store_true", help="Read deep-merge JSON patch from stdin")
    p_set.add_argument("--llm-provider", default=None)
    p_set.add_argument("--llm-base-url", default=None)
    p_set.add_argument("--llm-model", default=None)
    p_set.add_argument("--llm-key", default=None)
    p_set.add_argument("--tts-provider", default=None)
    p_set.add_argument("--qwen-key", default=None)
    p_set.add_argument("--qwen-tts-base-url", default=None)
    p_set.add_argument("--qwen-tts-model", default=None)
    p_set.add_argument("--qwen-voice-id", default=None)
    p_set.add_argument("--fish-key", default=None)
    p_set.add_argument("--fish-voice-id", default=None)
    p_set.add_argument("--stt-provider", default=None)
    p_set.add_argument("--stt-base-url", default=None)
    p_set.add_argument("--stt-model", default=None)
    p_set.add_argument("--stt-key", default=None)
    p_set.add_argument("--qwen-stt-base-url", default=None)
    p_set.add_argument("--qwen-stt-model", default=None)
    p_set.add_argument("--persona-lang", choices=("zh", "ja", "en"), default=None)
    p_set.add_argument("--speech-lang", choices=("zh", "ja-zh"), default=None, help="zh=Chinese speech, ja-zh=Japanese speech + Chinese subs")

    p_clone = sub.add_parser("qwen-clone-voice", help="Enroll 5-60s audio sample for custom Qwen3-TTS-VC voice")
    p_clone.add_argument("audio", type=Path, help="Path to 5-60s WAV/MP3 reference audio")
    p_clone.add_argument("--name", default="kurisu", help="Preferred voice name")
    p_clone.add_argument("--target-model", default="qwen3-tts-vc-2026-01-22", help="Target VC synthesis model")
    p_clone.add_argument("--base-url", default=None, help="DashScope API v1 URL override")
    p_clone.add_argument("--api-key", default=None, help="Qwen API key (defaults to config/env)")
    p_clone.add_argument("--apply", action="store_true", help="Write resulting model + voice_id to config")

    p_chat = sub.add_parser("chat", help="Send one chat turn headlessly")
    p_chat.add_argument("text", help="Message to send")

    p_fadd = sub.add_parser("fact-add", help="Add confirmed long-term memory fact")
    p_fadd.add_argument("key")
    p_fadd.add_argument("value")
    p_fadd.add_argument("--keywords", default="", help="Comma-separated trigger keywords (sets always=false)")
    p_fadd.add_argument("--since", default="", help="Date label")

    sub.add_parser("fact-list", help="List confirmed facts")
    p_fdel = sub.add_parser("fact-forget", help="Forget and tombstone a fact")
    p_fdel.add_argument("key")

    p_ss = sub.add_parser("export-screenshots", help="Render 320x170 screenshots of all views headlessly")
    p_ss.add_argument("--out", type=Path, default=Path("screenshots"))

    args = parser.parse_args(argv)
    if args.cmd in (None, "ui"):
        from cp0_amadeus.ui.app import AmadeusApp
        app = AmadeusApp(config_dir=args.config_dir)
        app.loop()
        return 0

    if args.cmd == "export-screenshots":
        return _cmd_screenshots(args.out)

    cfg = ConfigStore(config_dir=args.config_dir) if args.config_dir else ConfigStore()
    store = BrainStore(cfg.db_path)
    store.ensure_identity(cfg.get("persona", "language", default="zh"))
    try:
        if args.cmd == "status":
            return _cmd_status(cfg, store)
        if args.cmd == "doctor":
            return _cmd_doctor(cfg)
        if args.cmd == "set-config":
            return _cmd_set_config(cfg, args)
        if args.cmd == "qwen-clone-voice":
            return _cmd_clone_voice(cfg, args)
        if args.cmd == "chat":
            return _cmd_chat(cfg, store, args.text)
        if args.cmd == "fact-add":
            kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
            ok = store.put_fact(args.key, args.value, always=not bool(kws), keywords=kws, since=args.since)
            print(json.dumps({"ok": ok}, ensure_ascii=False))
            return 0 if ok else 1
        if args.cmd == "fact-list":
            print(json.dumps(store.list_facts(), ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "fact-forget":
            ok = store.forget_fact(args.key)
            print(json.dumps({"ok": ok}, ensure_ascii=False))
            return 0 if ok else 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
