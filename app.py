import streamlit as st
import os
import subprocess
import zipfile
import shutil

st.set_page_config(page_title="Multi-Clipper", page_icon="✂️", layout="wide")
st.title("✂️ Multi-Clipper — YouTube + Upload → TikTok / Instagram")

TEMP_DIR = "temp_input"
OUTPUT_DIR = "clips_output"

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


def download_youtube(url, output_path):
    """
    Download best available mp4 with audio.
    Uses android player_client so it works WITHOUT Deno/Node JS runtime
    (required on Streamlit Cloud).
    """
    # Try several strategies in order
    strategies = [
        # 1) Android client – no JS needed, usually works on servers
        [
            "yt-dlp",
            "--extractor-args", "youtube:player_client=android",
            "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "-o", output_path,
            "--no-playlist",
            "--force-overwrites",
            "--no-warnings",
            url,
        ],
        # 2) android_vr fallback
        [
            "yt-dlp",
            "--extractor-args", "youtube:player_client=android_vr",
            "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "-o", output_path,
            "--no-playlist",
            "--force-overwrites",
            "--no-warnings",
            url,
        ],
        # 3) last resort – any format, let yt-dlp choose
        [
            "yt-dlp",
            "--extractor-args", "youtube:player_client=android",
            "-f", "best",
            "--merge-output-format", "mp4",
            "-o", output_path,
            "--no-playlist",
            "--force-overwrites",
            url,
        ],
    ]

    last_err = ""
    for cmd in strategies:
        # clean previous attempt
        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception:
                pass

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 10000:
            return True, ""
        last_err = (result.stderr or result.stdout or "")[-800:]

    return False, last_err


def build_ffmpeg_filter(aspect, target_height, orig_w, orig_h):
    """Return vf filter string for crop + scale"""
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

    # center crop to target ratio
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
    """Cut + optional re-encode with filter"""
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
    target_height = {
        "Original": 0,
        "720p": 720,
        "1080p": 1080,
        "1440p": 1440,
    }[resolution]

    st.markdown("---")
    if st.button("🗑️ Șterge tot și resetează", type="secondary"):
        shutil.rmtree(TEMP_DIR, ignore_errors=True)
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        for f in ["toate_clipurile.zip"]:
            if os.path.exists(f):
                os.remove(f)
        st.session_state.pop("yt_downloaded", None)
        st.rerun()

# ===================== SOURCE =====================
st.subheader("1. Sursă video")
source_type = st.radio("Alege sursa", ["📤 Upload fișier", "🔗 Link YouTube"], horizontal=True)

input_path = None

if source_type == "📤 Upload fișier":
    uploaded_file = st.file_uploader("Încarcă videoclipul (MP4)", type=["mp4", "mov", "mkv", "webm"])
    if uploaded_file is not None:
        input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")
        with open(input_path, "wb") as f:
            f.write(uploaded_file.read())
        st.success("✅ Videoclip încărcat!")
else:
    yt_url = st.text_input("Lipește linkul YouTube", placeholder="https://www.youtube.com/watch?v=...")
    if yt_url:
        if st.button("⬇️ Descarcă de pe YouTube"):
            with st.spinner("Se descarcă video-ul... (poate dura 30-90 secunde)"):
                input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")
                if os.path.exists(input_path):
                    os.remove(input_path)
                ok, err = download_youtube(yt_url, input_path)
                if ok and os.path.exists(input_path):
                    st.success("✅ Video descărcat de pe YouTube!")
                    st.session_state["yt_downloaded"] = True
                else:
                    st.error(
                        "Eroare la descărcare. Încearcă un alt video sau folosește Upload.\n\n"
                        f"Detalii tehnice:\n{err[:500] if err else 'necunoscut'}"
                    )
                    input_path = None

        if st.session_state.get("yt_downloaded") and os.path.exists(
            os.path.join(TEMP_DIR, "video_sursa.mp4")
        ):
            input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")

# ===================== PREVIEW + SETTINGS =====================
if input_path and os.path.exists(input_path):
    duration = get_video_duration(input_path)
    orig_w, orig_h = get_video_resolution(input_path)

    col1, col2 = st.columns([2, 1])
    with col1:
        st.video(input_path)
    with col2:
        st.markdown("**Informații video**")
        st.write(f"⏱️ Durată: **{duration:.1f}** secunde ({duration/60:.1f} min)")
        if orig_w and orig_h:
            st.write(f"📐 Rezoluție originală: **{orig_w}×{orig_h}**")
        st.write(f"📱 Format ales: **{aspect}**")
        st.write(f"🔍 Rezoluție țintă: **{resolution}**")

    st.subheader("2. Setări tăiere")

    mode = st.radio(
        "Mod de tăiere",
        ["Batch automat (segmente egale)", "Tăiere manuală (start + end)"],
        horizontal=True,
    )

    clips_to_make = []

    if mode == "Batch automat (segmente egale)":
        col_a, col_b = st.columns(2)
        with col_a:
            seg_length = st.number_input(
                "Lungime segment (secunde)", min_value=3, max_value=120, value=15
            )
        with col_b:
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

    else:  # manual
        col_a, col_b = st.columns(2)
        with col_a:
            start_time = st.number_input(
                "Start (secunde)",
                min_value=0.0,
                max_value=max(0.0, duration - 1),
                value=0.0,
                step=0.5,
            )
        with col_b:
            end_time = st.number_input(
                "End (secunde)",
                min_value=1.0,
                max_value=duration,
                value=min(15.0, duration),
                step=0.5,
            )

        if end_time <= start_time:
            st.warning("End trebuie să fie mai mare decât Start.")
        else:
            if st.button("🚀 Generează clipul selectat", type="primary"):
                clips_to_make.append(
                    (start_time, end_time - start_time, "clip_manual.mp4")
                )

    # ===================== PROCESS =====================
    if clips_to_make:
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
 comm.mkdir = OUTPUT_DIR
        os.makedirs(OUTPUT_DIR)

        vf = build_ffmpeg_filter(aspect, target_height, orig_w, orig_h)

        progress = st.progress(0)
        status = st.empty()
        generated = []

        for idx, (start, dur, filename) in enumerate(clips_to_make):
            status.info(f"Procesez {filename} ({start:.1f}s → {start+dur:.1f}s)...")
            out_path = os.path.join(OUTPUT_DIR, filename)
            ok = process_clip(input_path, out_path, start, dur, vf)
            if ok:
                generated.append((filename, out_path))
            progress.progress((idx + 1) / len(clips_to_make))

        status.success(f"✅ Gata! Am generat {len(generated)} clipuri.")

        st.subheader("3. Rezultate")

        zip_name = "toate_clipurile.zip"
        with zipfile.ZipFile(zip_name, "w", zipfile.ZIP_DEFLATED) as zipf:
            for fname, fpath in generated:
                zipf.write(fpath, fname)

        with open(zip_name, "rb") as f:
            st.download_button(
                "📥 DESCARCĂ TOATE CLIPURILE (ZIP)",
                f,
                file_name=zip_name,
                mime="application/zip",
                type="primary",
            )

        st.markdown("---")
        st.markdown("**Download individual:**")

        for fname, fpath in generated:
            col1, col2 = st.columns([3, 1])
            with col1:
                st.video(fpath)
            with col2:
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
    st.info("👆 Alege o sursă (upload sau link YouTube) pentru a începe.")
