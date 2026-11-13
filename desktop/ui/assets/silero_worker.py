"""Persistent Silero ONNX worker.

Loads the models once, then serves requests from stdin (one per line):

    <voice>\t<out_path>\t<text>\n

and answers ``OK`` or ``ERR <message>`` on stdout. The Rust app keeps this
process alive so only the first synthesis pays the model-load cost.
"""
import sys


def main() -> None:
    models = sys.argv[1]
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from silero_onnx import SileroTTS

    tts = SileroTTS(model_dir=models)
    print("READY", flush=True)

    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line:
            continue
        if line == "EXIT":
            break
        parts = line.split("\t", 2)
        if len(parts) < 3:
            print("ERR bad request", flush=True)
            continue
        voice, out, text = parts
        try:
            tts.synthesize_to_file(text, out, speaker=voice)
            print("OK", flush=True)
        except Exception as exc:  # keep the worker alive on per-request errors
            message = str(exc).replace("\n", " ")[:400]
            print("ERR " + message, flush=True)


if __name__ == "__main__":
    main()
