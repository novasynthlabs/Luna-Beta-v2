"""List Edge TTS en-US female voices (for Luna voice picker)."""
import asyncio
import json

import edge_tts


async def main() -> None:
    voices = await edge_tts.list_voices()
    us_f = [
        v
        for v in voices
        if str(v.get("Locale", "")).startswith("en-US")
        and "Female" in str(v.get("Gender", ""))
    ]
    us_f.sort(key=lambda x: x.get("ShortName", ""))

    print("=== en-US Female voices ===\n")
    for v in us_f:
        short = v.get("ShortName", "")
        friend = v.get("FriendlyName", "")
        print(f"{short:42}  {friend}")

    print(f"\nTotal en-US female: {len(us_f)}\n")

    # Multilingual / likely newer
    print("=== Likely advanced (Multilingual / Omni / HD-ish names) ===\n")
    for v in us_f:
        short = v.get("ShortName", "")
        if any(x in short for x in ("Multilingual", "Omni", "Dragon", "HD", "Turbo")):
            print(short, "|", v.get("FriendlyName", ""))
            print("  keys:", sorted(v.keys()))
            print("  full:", json.dumps(v, indent=2)[:800])
            print()

    # Dump all short names as JSON list
    from pathlib import Path

    names = [v.get("ShortName") for v in us_f]
    out = Path(__file__).resolve().parent.parent / "static" / "voices_en_us_female.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(names, indent=2), encoding="utf-8")
    print("Wrote", out)


if __name__ == "__main__":
    asyncio.run(main())
