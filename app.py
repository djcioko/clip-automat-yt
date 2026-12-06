import streamlit as st
import os
import subprocess
import zipfile
import shutil

st.set_page_config(page_title="Multi-Clipper", page_icon="✂️", layout="wide")
st.title("✂️ Multi-Clipper")
st.caption("Încarcă video → alegi START și END → generez clip → descarci (TikTok / Instagram / Original)")

TEMP_DIR = "temp_input"
OUTPUT_DIR = "clips_output"

for folder in [TEMP_DIR, OUTPUT_DIR]:
    os.makedirs(folder, exist_ok=True)


def get_video_duration(file_path):
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", file_path,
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
        "-of", "csv=s=x:p=0", file_path,
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        w, h = result.stdout.strip().split("x")
        return int(w), int(h)
    except Exception:
        return None, None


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
        return f"scale=-2:{target_height}" if target_height else None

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


# ---------- SIDEBAR: doar format ----------
with st.sidebar:
    st.header("Format ieșire")
    aspect = st.selectbox(
        "Aspect ratio",
        ["TikTok / Reels (9:16)", "Instagram Feed (1:1)", "Instagram Portrait (4:5)", "Original"],
        index=0,
    )
    resolution = st.selectbox(
        "Rezoluție",
        ["Original", "720p", "1080p"],
        index=0,
    )
    target_height = {"Original": 0, "720p": 720, "1080p": 1080}.get(resolution, 0)

    st.markdown("---")
    if st.button("🗑️ Resetează tot"):
        shutil.rmtree(TEMP_DIR, ignore_errors=True)
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        if os.path.exists("toate_clipurile.zip"):
            os.remove("toate_clipurile.zip")
        st.session_state.clear()
        st.rerun()

# ---------- 1. UPLOAD (principal) ----------
st.header("1. Încarcă videoclipul")
uploaded = st.file_uploader(
    "Alege fișierul video de pe calculator",
    type=["mp4", "mov", "mkv", "webm"],
)

input_path = None
if uploaded is not None:
    input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")
    with open(input_path, "wb") as f:
        f.write(uploaded.read())
    st.success("Video încărcat!")

# YouTube opțional, ascuns
with st.expander("Opțional: link YouTube (deseori nu merge pe server)"):
    st.write(
        "YouTube blochează deseori download-ul de pe Streamlit. "
        "Cel mai sigur e să descarci video-ul pe PC și să-l încarci mai sus."
    )
    yt_url = st.text_input("Link YouTube")
    if yt_url and st.button("Încearcă download YouTube"):
        with st.spinner("Se descarcă..."):
            out = os.path.join(TEMP_DIR, "video_sursa.mp4")
            if os.path.exists(out):
                os.remove(out)
            cmd = [
                "yt-dlp",
                "--extractor-args", "youtube:player_client=android",
                "-f", "best[ext=mp4]/best",
                "--merge-output-format", "mp4",
                "-o", out,
                "--no-playlist",
                "--force-overwrites",
                yt_url,
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 10000:
                input_path = out
                st.success("Descărcat de pe YouTube!")
                st.session_state["from_yt"] = True
            else:
                st.error("Nu a mers. Folosește Upload de mai sus.")

if st.session_state.get("from_yt") and os.path.exists(os.path.join(TEMP_DIR, "video_sursa.mp4")):
    input_path = os.path.join(TEMP_DIR, "video_sursa.mp4")

# ---------- 2. TIMP TAIERE + GENERARE ----------
if input_path and os.path.exists(input_path):
    duration = get_video_duration(input_path)
    orig_w, orig_h = get_video_resolution(input_path)

    st.header("2. Previzualizare")
    st.video(input_path)
    st.write(
        f"Durată totală: **{duration:.1f} secunde** ({sec_to_mmss(duration)})"
        + (f" | Rezoluție: **{orig_w}×{orig_h}**" if orig_w else "")
    )

    st.header("3. TIMPI DE TĂIERE — alege START și END")
    st.markdown("Trage slider-ele ca să alegi din ce secundă până în ce secundă vrei clipul.")

    col_a, col_b = st.columns(2)
    with col_a:
        start_time = st.slider(
            "START (de la secunda)",
            min_value=0.0,
            max_value=max(0.5, duration - 0.5),
            value=0.0,
            step=0.5,
            key="start_slider",
        )
        st.markdown(f"### START: `{sec_to_mmss(start_time)}`")
    with col_b:
        end_time = st.slider(
            "END (până la secunda)",
            min_value=0.5,
            max_value=float(max(duration, 1.0)),
            value=min(15.0, float(duration)),
            step=0.5,
            key="end_slider",
        )
        st.markdown(f"### END: `{sec_to_mmss(end_time)}`")

    if end_time <= start_time:
        st.error("END trebuie să fie mai mare decât START. Mută slider-ele.")
        clips_ready = False
        clip_dur = 0
    else:
        clip_dur = end_time - start_time
        st.success(
            f"Clip selectat: **{sec_to_mmss(start_time)} → {sec_to_mmss(end_time)}** "
            f"(lungime **{clip_dur:.1f}s**) | Format: **{aspect}**"
        )
        clips_ready = True

    st.markdown("---")
    st.subheader("Sau tăiere automată (batch)")
    use_batch = st.checkbox("Folosește batch (segmente egale în loc de Start/End)")
    seg_length = 15
    max_clips = 10
    if use_batch:
        c1, c2 = st.columns(2)
        with c1:
            seg_length = st.number_input("Lungime fiecare segment (secunde)", 3, 120, 15)
        with c2:
            max_clips = st.number_input("Câte clipuri maxim", 1, 50, 10)

    # Buton generare
    if st.button("🚀 GENEREAZĂ CLIPUL / CLIPURILE", type="primary", use_container_width=True):
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        os.makedirs(OUTPUT_DIR)

        vf = build_ffmpeg_filter(aspect, target_height, orig_w, orig_h)
        jobs = []

        if use_batch:
            for i in range(int(max_clips)):
                s = i * seg_length
                if s >= duration:
                    break
                d = min(seg_length, duration - s)
                jobs.append((s, d, f"clip_{i+1:02d}.mp4"))
        else:
            if not clips_ready:
                st.error("Corectează START / END înainte.")
            else:
                jobs.append((start_time, clip_dur, "clip_01.mp4"))

        if jobs:
            bar = st.progress(0)
            msg = st.empty()
            generated = []

            for i, (s, d, name) in enumerate(jobs):
                msg.info(f"Tai {name}: {sec_to_mmss(s)} → {sec_to_mmss(s + d)} ...")
                out = os.path.join(OUTPUT_DIR, name)
                if process_clip(input_path, out, s, d, vf):
                    generated.append((name, out))
                bar.progress((i + 1) / len(jobs))

            if not generated:
                st.error("Nu s-a generat niciun clip. Verifică dacă ffmpeg e instalat (packages.txt).")
            else:
                st.success(f"Gata! {len(generated)} clip(uri) generate.")

                st.header("4. DESCARCĂ")

                # ZIP
                zip_name = "toate_clipurile.zip"
                with zipfile.ZipFile(zip_name, "w", zipfile.ZIP_DEFLATED) as zf:
                    for name, path in generated:
                        zf.write(path, name)

                with open(zip_name, "rb") as f:
                    st.download_button(
                        "📥 Descarcă TOATE în ZIP",
                        f,
                        file_name=zip_name,
                        mime="application/zip",
                        type="primary",
                        use_container_width=True,
                    )

                st.markdown("**Sau fiecare clip separat:**")
                for name, path in generated:
                    left, right = st.columns([3, 1])
                    with left:
                        st.video(path)
                    with right:
                        st.write(name)
                        with open(path, "rb") as f:
                            st.download_button(
                                "⬇️ Descarcă",
                                f,
                                file_name=name,
                                mime="video/mp4",
                                key=f"dl_{name}",
                            )

else:
    st.info(
        "👆 **Pasul 1:** apasă pe zona de mai sus și alege un video de pe calculator.\n\n"
        "După upload apar **slider-ele START și END** ca să tai exact ce vrei, "
        "apoi butonul de generare și download."
    )
