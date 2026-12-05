import streamlit as st
import os
import subprocess
import zipfile
import shutil

st.set_page_config(page_title="Multi-Clipper", page_icon="✂️", layout="wide")
st.title("✂️ Multi-Clipper — YouTube + Upload → TikTok / Instagram")

TEMP_DIR = "temp_input"
OUTPUT_DIR = "clips_output"
COOKIES_PATH = os.path.join(TEMP_DIR, "cookies.txt")

for folder in [TEMP_DIR, OUTPUT_DIR]:
    if not os.path.exists(folder):
        os.makedirs(folder)


def get_video_duration(file_path):
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", file_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        return float(result.stdout.strip())
    except Exception:
        return 0.0


def get_video_resolution(file_path):
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=s=x:p=0", file_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        w, h = result.stdout.strip().split("x")
        return int(w), int(h)
    except Exception:
        return None, None


def download_youtube(url, output_path, cookies_file=None):
    """Download with android client + optional cookies to bypass bot check."""
    base = [
        "yt-dlp",
        "--extractor-args", "youtube:player_client=android,android_vr,ios",
        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", output_path,
        "--no-playlist",
        "--force-overwrites",
    ]
    if cookies_file and os.path.exists(cookies_file):
        base += ["--cookies", cookies_file]

    strategies = [
        base + [url],
        # fallback simpler format
        [
            "yt-dlp",
            "--extractor-args", "youtube:player_client=android",
            "-f", "best",
            "--merge-output-format", "mp4",
            "-o", output_path,
            "--no-playlist",
            "--force-overwrites",
        ] + (["--cookies", cookies_file] if cookies_file and os.path.exists(cookies_file) else []) + [url],
    ]

    last_err = ""
    for cmd in strategies:
        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception:
                pass
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 10000:
            return True, ""
        last_err = (result.stderr or result.stdout or "")[-900:]
    return False, last_err


def build_ffmpeg_filter(aspect, target_height, orig_w, orig_h):
    if aspect == "Original":
        if target_height and target_height > 0 and orig_h and target_height != orig_h:
            return f"scale=-2:{target_height}"
        return None

    ratios = {
        "TikTok / Reels (9:16)": 9 / 16,
        "Instagram Feed (1:1)": 1 / 1,
        "Instagram Portrait (4:5)": 4 / 5,
    }
    target_ratio = ratios.get(aspect, 9 / 16)

    if not orig_w or not orig_h:
        if target_height:
            return f"scale=-2:{target_height}"
        return None

    orig_ratio = orig_w / orig_h
    if abs(orig_ratio - target_ratio) < 0.02:
        if target_height and target_height != orig_h:
            return f"scale=-2:{target_height}"
        return None

    if orig_ratio > target_ratio:
        new_w = int(orig_h * target_ratio)
        crop = f"crop={new_w}:{orig_h}"
    else:
        new_h = int(orig_w / target_ratio)
        crop = f"crop={orig_w}:{new_h}"

    if target_height and target_height > 0:
        return f"{crop},scale=-2:{target_height}"
    return crop


def process_clip(input_path, output_path, start, duration, vf_filter):
    cmd = ["ffmpeg", "-y", "-ss", str(start), "-t", str(duration), "-i", input_path]
    if vf_filter:
        cmd += [
            "-vf", vf_filter,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            output_path,
        ]
    else:
        cmd += ["-c", "copy", output_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


def sec_to_mmss(sec):
    m = int(sec // 60)
    s = int(sec % 60)
    return f"{m:02d}:{s:02d}"


# ===================== SIDEBAR =====================
with st.sidebar:
    st.header("⚙️ Setări globale")
    aspect = st.selectbox(
        "Format ieșire (aspect ratio)",
        ["Original", "TikTok / Reels (9:16)", "Instagram Feed (1:1)", "Instagram Portrait (4:5)"],
        index=1,
    )
    resolution = st.selectbox(
        "Rezoluție (înălțime)",
        ["Original", "720p", "1080p", "1440p"],
        index=0,
    )
    target_height = {"Original": 0, "720p": 720, "1080p": 1080, "1440p": 1440}[resolution]

    st.markdown("---")
    st.caption("Opțional: cookies.txt (pentru YouTube blocat)")
    cookies_up = st.file_uploader("cookies.txt", type=["txt"], key="cookies")
    if cookies_up:
        with open(COOKIES_PATH, "wb") as f:
            f.write(cookies_up.read())
        st.success("Cookies încărcate")

    st.markdown("---")
    if st.button("🗑️ Șterge tot și resetează", type="secondary"):
        shutil.rmtree(TEMP_DIR, ignore_errors=True)
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        for f in ["toate_clipurile.zip"]:
            if os.path.exists(f):
                os.remove(f)
        for k in list(st.session_state.keys()):
            if k.startswith("yt_") or k == "manual_cuts":
                del st.session_state[k]
        st.rerun()

# ===================== SOURCE =====================
st.subheader("1. Sursă video")
source_type = st.radio(
    "Alege sursa",
    ["📤 Upload fișier (recomandat)", "🔗 Link YouTube"],
    horizontal=True,
)

input_path = None

if source_type.startswith("📤"):
    uploaded_file = st.file_uploader(
        "Încarcă videoclipul (MP4 / MOV / MKV / WEBM)",
        type=["mp4", "mov", "mkv", "webm"],
    )
    if uploaded_file is not None:
        input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")
        with open(input_path, "wb") as f:
            f.write(uploaded_file.read())
        st.success("✅ Videoclip încărcat!")
else:
    st.warning(
        "⚠️ YouTube blochează deseori serverele Streamlit (\"Sign in to confirm you're not a bot\"). "
        "Cel mai stabil: descarcă video-ul pe PC și folosește **Upload**. "
        "Alternativ: urcă un fișier `cookies.txt` din browser (extensie Get cookies.txt LOCALLY)."
    )
    yt_url = st.text_input("Lipește linkul YouTube", placeholder="https://www.youtube.com/watch?v=...")
    if yt_url and st.button("⬇️ Descarcă de pe YouTube"):
        with st.spinner("Se descarcă... (30–90 sec)"):
            input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")
            if os.path.exists(input_path):
                os.remove(input_path)
            cookies = COOKIES_PATH if os.path.exists(COOKIES_PATH) else None
            ok, err = download_youtube(yt_url, input_path, cookies)
            if ok and os.path.exists(input_path):
                st.success("✅ Video descărcat!")
                st.session_state["yt_downloaded"] = True
            else:
                st.error(
                    "Eroare la descărcare (bot check YouTube).\n"
                    "Soluție rapidă: descarcă video-ul pe calculator → folosește Upload.\n\n"
                    f"Detalii: {err[:400] if err else 'necunoscut'}"
                )
                input_path = None

    if st.session_state.get("yt_downloaded") and os.path.exists(os.path.join(TEMP_DIR, "video_sursa.mp4")):
        input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")

# ===================== PREVIEW + CUT SETTINGS =====================
if input_path and os.path.exists(input_path):
    duration = get_video_duration(input_path)
    orig_w, orig_h = get_video_resolution(input_path)

    col1, col2 = st.columns([2, 1])
    with col1:
        st.video(input_path)
    with col2:
        st.markdown("**Informații video**")
        st.write(f"⏱️ Durată totală: **{duration:.1f}s** ({sec_to_mmss(duration)})")
        if orig_w and orig_h:
            st.write(f"📐 Rezoluție: **{orig_w}×{orig_h}**")
        st.write(f"📱 Format ieșire: **{aspect}**")
        st.write(f"🔍 Rezoluție țintă: **{resolution}**")

    st.subheader("2. Alege ce tai din film")

    mode = st.radio(
        "Mod de tăiere",
        [
            "✂️ Tăiere manuală (aleg Start + End) — recomandat",
            "📦 Batch automat (segmente egale)",
        ],
        horizontal=False,
    )

    clips_to_make = []

    if mode.startswith("✂️"):
        st.markdown("**Selectează intervalul pe care vrei să-l tai și salvezi:**")

        # Sliders for easier selection
        c1, c2 = st.columns(2)
        with c1:
            start_time = st.slider(
                "▶️ Start (secunde)",
                min_value=0.0,
                max_value=max(0.1, duration - 0.5),
                value=0.0,
                step=0.5,
                help="De la ce secundă începe clipul",
            )
            st.caption(f"Start: **{sec_to_mmss(start_time)}**")
        with c2:
            end_time = st.slider(
                "⏹️ End (secunde)",
                min_value=0.5,
                max_value=float(duration),
                value=min(15.0, float(duration)),
                step=0.5,
                help="Până la ce secundă se taie",
            )
            st.caption(f"End: **{sec_to_mmss(end_time)}**")

        if end_time <= start_time:
            st.error("End trebuie să fie **mai mare** decât Start.")
        else:
            clip_len = end_time - start_time
            st.info(
                f"Vei genera un clip de **{clip_len:.1f}s** "
                f"({sec_to_mmss(start_time)} → {sec_to_mmss(end_time)}) "
                f"în format **{aspect}**"
            )

            # Optional: queue multiple manual cuts
            if "manual_cuts" not in st.session_state:
                st.session_state["manual_cuts"] = []

            b1, b2, b3 = st.columns(3)
            with b1:
                if st.button("➕ Adaugă acest interval în listă"):
                    st.session_state["manual_cuts"].append(
                        (start_time, end_time - start_time)
                    )
                    st.rerun()
            with b2:
                if st.button("🚀 Generează DOAR acest clip", type="primary"):
                    clips_to_make = [
                        (start_time, end_time - start_time, "clip_01.mp4")
                    ]
            with b3:
                if st.session_state["manual_cuts"] and st.button(
                    "🚀 Generează TOATE din listă", type="primary"
                ):
                    for i, (s, d) in enumerate(st.session_state["manual_cuts"]):
                        clips_to_make.append((s, d, f"clip_{i+1:02d}.mp4"))

            if st.session_state["manual_cuts"]:
                st.markdown("**Intervale în listă:**")
                for i, (s, d) in enumerate(st.session_state["manual_cuts"]):
                    st.write(f"{i+1}. {sec_to_mmss(s)} → {sec_to_mmss(s+d)} ({d:.1f}s)")
                if st.button("🗑️ Golește lista"):
                    st.session_state["manual_cuts"] = []
                    st.rerun()

    else:  # batch
        c1, c2 = st.columns(2)
        with c1:
            seg_length = st.number_input(
                "Lungime segment (secunde)", min_value=3, max_value=180, value=15
            )
        with c2:
            max_clips = st.number_input(
                "Număr maxim de clipuri", min_value=1, max_value=100, value=20
            )

        if st.button("🚀 Începe Tăierea Automată", type="primary"):
            for i in range(max_clips):
                start = i * seg_length
                if start >= duration:
                    break
                end = min(start + seg_length, duration)
                clips_to_make.append((start, end - start, f"clip_{i+1:02d}.mp4"))

    # ===================== PROCESS + DOWNLOAD =====================
    if clips_to_make:
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        os.makedirs(OUTPUT_DIR)

        vf = build_ffmpeg_filter(aspect, target_height, orig_w, orig_h)

        progress = st.progress(0)
        status = st.empty()
        generated = []

        for idx, (start, dur, filename) in enumerate(clips_to_make):
            status.info(
                f"Procesez {filename} ({sec_to_mmss(start)} → {sec_to_mmss(start+dur)})..."
            )
            out_path = os.path.join(OUTPUT_DIR, filename)
            ok = process_clip(input_path, out_path, start, dur, vf)
            if ok:
                generated.append((filename, out_path))
            progress.progress((idx + 1) / len(clips_to_make))

        if not generated:
            status.error("Niciun clip nu a putut fi generat. Verifică ffmpeg.")
        else:
            status.success(f"✅ Gata! Am generat {len(generated)} clipuri.")

            st.subheader("3. Descarcă clipurile")

            # ZIP all
            zip_name = "toate_clipurile.zip"
            with zipfile.ZipFile(zip_name, "w", zipfile.ZIP_DEFLATED) as zipf:
                for fname, fpath in generated:
                    zipf.write(fpath, fname)

            with open(zip_name, "rb") as f:
                st.download_button(
                    "📥 DESCARCĂ TOATE (ZIP)",
                    f,
                    file_name=zip_name,
                    mime="application/zip",
                    type="primary",
                )

            st.markdown("---")
            st.markdown("**Sau download clip cu clip:**")

            for fname, fpath in generated:
                c1, c2 = st.columns([3, 1])
                with c1:
                    st.video(fpath)
                with c2:
                    st.caption(fname)
                    with open(fpath, "rb") as f:
                        st.download_button(
                            f"⬇️ {fname}",
                            f,
                            file_name=fname,
                            mime="video/mp4",
                            key=f"dl_{fname}",
                        )

else:
    st.info(
        "👆 **Recomandare:** folosește **Upload fișier** (cel mai stabil).\n\n"
        "După ce ai video-ul, poți alege **Start + End** cu slider și generez clipul "
        "în format TikTok / Instagram, apoi descarci individual sau ZIP."
    )
