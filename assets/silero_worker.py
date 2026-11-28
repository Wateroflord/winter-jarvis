"""Отдельный процесс для голоса Silero (своя маленькая Python + PyTorch, чтобы не раздувать Джарвиса).

Запуск: python.exe silero_worker.py <папка lib> <модель .pt>. Читает строки JSON {"text", "speaker"} из stdin,
отвечает строкой JSON {"sr": 48000, "pcm": base64(int16)} или {"error": "..."}.
"""
import base64
import json
import sys

sys.path.insert(0, sys.argv[1])

import torch  # noqa: E402

torch.set_num_threads(4)
model = torch.package.PackageImporter(sys.argv[2]).load_pickle("tts_models", "model")
model.to(torch.device("cpu"))
print(json.dumps({"ready": True, "speakers": list(getattr(model, "speakers", []))}), flush=True)

for line in sys.stdin:
    try:
        req = json.loads(line)
        audio = model.apply_tts(text=req["text"], speaker=req.get("speaker") or "aidar", sample_rate=48000,
                                put_accent=True, put_yo=True)
        pcm = (audio.clamp(-1, 1) * 32767).to(torch.int16).numpy().tobytes()
        print(json.dumps({"sr": 48000, "pcm": base64.b64encode(pcm).decode()}), flush=True)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{e.__class__.__name__}: {e}"}), flush=True)
