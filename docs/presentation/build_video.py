"""Assembles video/odins-ledger.mp4 from slides/*.png and audio/*.wav with ffmpeg.

    python docs/presentation/build_video.py
Each slide shows for as long as its narration; the voice slide (11) plays the narration, then the spoken question,
then the spoken answer, both from the live service. Needs ffmpeg.
"""
import os
import subprocess

D = os.path.dirname(os.path.abspath(__file__))
V = os.path.join(D, "video")
os.makedirs(V, exist_ok=True)
N = 17
VOICE_SLIDE = 12
LEAD, TAIL = 0.35, 0.6


def run(*a):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *a], check=True)


def dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


total = 0.0
segs = []
for i in range(1, N + 1):
    narr = f"{D}/audio/a{i:02d}.wav"
    audio = f"{V}/p{i:02d}.wav"
    if i == VOICE_SLIDE:
        # narration, a pause, the spoken question, a pause, the spoken answer
        run("-i", narr, "-i", f"{D}/audio/voice_q.wav", "-i", f"{D}/audio/voice_a.wav", "-filter_complex",
            f"[0:a]adelay={int(LEAD*1000)}|{int(LEAD*1000)},apad=pad_dur=0.7[a];[1:a]apad=pad_dur=0.8[b];[2:a]apad=pad_dur={TAIL}[c];"
            "[a][b][c]concat=n=3:v=0:a=1[out]", "-map", "[out]", "-ar", "44100", "-ac", "1", audio)
    else:
        run("-i", narr, "-af", f"adelay={int(LEAD*1000)}|{int(LEAD*1000)},apad=pad_dur={TAIL}", "-ar", "44100", "-ac", "1", audio)
    d = dur(audio)
    total += d
    seg = f"{V}/seg{i:02d}.mp4"
    run("-loop", "1", "-framerate", "30", "-i", f"{D}/slides/s{i:02d}.png", "-i", audio, "-t", f"{d:.3f}",
        "-c:v", "libx264", "-tune", "stillimage", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-vf", "scale=1920:1080",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "1", "-movflags", "+faststart", seg)
    segs.append(seg)
    print(f"slide {i:02d}: {d:5.1f}s")

lst = f"{V}/list.txt"
open(lst, "w").write("".join(f"file '{s}'\n" for s in segs))
out = f"{V}/odins-ledger.mp4"
run("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out)
print(f"total {total:.1f}s = {int(total // 60)}:{int(total % 60):02d}  ->  {out}  ({os.path.getsize(out) / 1e6:.1f} MB)")
