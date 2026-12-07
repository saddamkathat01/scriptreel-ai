import os
import re
import time
import json
import uuid
import shutil
import random
import asyncio
import urllib.parse
import subprocess
import traceback
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor

import requests
import streamlit as st
import edge_tts
import imageio_ffmpeg
import pysubs2
from mutagen.mp3 import MP3
from PIL import Image, ImageDraw, ImageFilter
from google import genai

# --- 1. SECURE SECRETS LOADING (HIDDEN FROM USERS) ---
def get_secret(key_name, default=""):
    try:
        return st.secrets.get(key_name, os.environ.get(key_name, default))
    except Exception:
        return os.environ.get(key_name, default)

GEMINI_API_KEY = get_secret("GEMINI_API_KEY")
GROQ_API_KEY = get_secret("GROQ_API_KEY")
ACCESS_CODE = get_secret("APP_ACCESS_CODE", "")
FFMPEG_EXE = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()

os.makedirs("workspaces", exist_ok=True)

# --- 2. RESILIENT DUAL-ENGINE AI GENERATOR ---
def call_ai_with_fallback(prompt):
    error_log = []

    # 1. Primary Engine: Google Gemini 3.5 / Gemma 3
    if GEMINI_API_KEY:
        client = genai.Client(api_key=GEMINI_API_KEY.strip())
        for model_name in ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemma-3-27b-it"]:
            try:
                res = client.models.generate_content(model=model_name, contents=prompt)
                if res and res.text:
                    return res.text.strip()
            except Exception as e:
                error_log.append(f"[{model_name}] -> {type(e).__name__}: {str(e)[:100]}")
                time.sleep(0.5)

    # 2. Secondary Failover Engine: Groq
    if GROQ_API_KEY:
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY.strip()}",
            "Content-Type": "application/json"
        }
        groq_candidates = [
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-20b"
        ]
        for g_model in groq_candidates:
            try:
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json={
                        "model": g_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.7
                    },
                    timeout=20
                )
                if r.status_code == 200:
                    content = r.json()["choices"][0]["message"]["content"].strip()
                    if content:
                        return content
                error_log.append(f"[Groq {g_model}] -> HTTP {r.status_code}")
            except Exception as e:
                error_log.append(f"[Groq {g_model}] -> {type(e).__name__}: {str(e)[:80]}")

    if not error_log:
        raise RuntimeError("No API keys configured in .streamlit/secrets.toml")
    raise RuntimeError("\n".join(error_log))

# --- 3. PAGE CONFIG & CLEAN SAAS STYLING ---
st.set_page_config(page_title="ClipForge AI — Automated Video Studio", page_icon="🎬", layout="centered")

st.markdown("""
<style>
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    .stDeployButton {display: none;}
    .hero-title {font-size: 2.3rem; font-weight: 800; background: linear-gradient(90deg, #FACC15, #FB923C); -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin-bottom: 0;}
    .hero-sub {color: #9CA3AF; font-size: 1rem; margin-bottom: 1.5rem;}
</style>
""", unsafe_allow_html=True)

st.markdown('<p class="hero-title">🎬 ClipForge AI Studio</p>', unsafe_allow_html=True)
st.markdown('<p class="hero-sub">Turn any script into a smooth video with dynamic motion, transitions & synced captions.</p>', unsafe_allow_html=True)

if ACCESS_CODE:
    user_code = st.text_input("🔐 Enter Beta Access Code", type="password")
    if user_code != ACCESS_CODE:
        st.info("This studio is currently in private beta. Enter your access code to continue.")
        st.stop()

# --- 4. RATE LIMITING & WORKSPACE CLEANUP ---
if "last_render_ts" not in st.session_state:
    st.session_state.last_render_ts = 0

def cleanup_old_workspaces(max_age_sec=1800):
    now = time.time()
    for folder in os.listdir("workspaces"):
        p = os.path.join("workspaces", folder)
        if os.path.isdir(p) and (now - os.path.getmtime(p)) > max_age_sec:
            shutil.rmtree(p, ignore_errors=True)

cleanup_old_workspaces()

# --- 5. CREATOR UI (WITH FORM SO NO CTRL+ENTER NEEDED) ---
tab_script, tab_topic = st.tabs(["✍️ Paste Your Script (Recommended)", "✨ Generate Script from Topic"])

with tab_topic:
    col_t1, col_t2 = st.columns([3, 1])
    with col_t1:
        topic_input = st.text_input("Video Topic", placeholder="e.g., 3 Psychological Tricks That Make People Respect You Instantly")
    with col_t2:
        gen_lang = st.selectbox("Language", ["English", "Hindi"])
    if st.button("🪄 Draft Script with AI"):
        if not topic_input.strip():
            st.warning("Please enter a topic first.")
        else:
            with st.spinner("Writing high-retention script..."):
                try:
                    p = f"""Write a punchy 45-60 word viral short video script about "{topic_input}" in {gen_lang}.
                    Start with a strong hook. Return ONLY the plain spoken script text (4 to 6 short sentences). No scene labels, no emojis."""
                    draft = call_ai_with_fallback(p)
                    st.session_state["script_box"] = draft
                    st.success("Script drafted! Review or edit it below.")
                except Exception as e:
                    st.error("AI servers are busy right now. Please try again in a few seconds or paste your script manually.")

with tab_script:
    st.caption("Paste or type your script below, then click Generate Studio Video directly (no Ctrl+Enter needed).")

with st.form("video_studio_form", clear_on_submit=False):
    script_text = st.text_area(
        "📜 Final Video Script",
        key="script_box",
        height=150,
        placeholder="Most people waste 3 hours every day without realizing it.\nHere are 3 hidden keyboard shortcuts that double your speed.\nFirst, press Control Shift T to reopen any accidentally closed browser tab..."
    )

    c1, c2, c3 = st.columns(3)
    with c1:
        aspect_choice = st.selectbox("Format", ["9:16 Shorts / Reels", "16:9 YouTube Widescreen"])
    with c2:
        voice_choice = st.selectbox("Narrator Voice", [
            "Indian English (Male)",
            "Indian English (Female)",
            "Hindi (Male)",
            "Hindi (Female)",
            "US Deep Narrator (Male)"
        ])
    with c3:
        caption_theme = st.selectbox("Caption Style", [
            "Hormozi Active Pop (Yellow)",
            "Clean White Box",
            "Cyber Cyan Glow",
            "No Captions"
        ])

    with st.expander("🎨 Optional Visual & Audio Customization"):
        ec1, ec2, ec3 = st.columns(3)
        with ec1:
            visual_source = st.selectbox("Visual Style", ["Auto HD Stock + Motion", "Sleek Dark Studio Motion"])
        with ec2:
            pace_choice = st.selectbox("Voice Pacing", ["Normal", "Energetic (+8%)", "Fast (+15%)"])
        with ec3:
            show_progress_bar = st.checkbox("Show Retention Progress Bar", value=True)
        uploaded_bgm = st.file_uploader("Upload Background Music (MP3, optional)", type=["mp3"])

    submitted = st.form_submit_button("🚀 Generate Studio Video", type="primary", use_container_width=True)

VOICE_MAP = {
    "Indian English (Male)": "en-IN-PrabhatNeural",
    "Indian English (Female)": "en-IN-NeerjaNeural",
    "Hindi (Male)": "hi-IN-MadhurNeural",
    "Hindi (Female)": "hi-IN-SwaraNeural",
    "US Deep Narrator (Male)": "en-US-ChristopherNeural"
}
RATE_MAP = {"Normal": "+0%", "Energetic (+8%)": "+8%", "Fast (+15%)": "+15%"}

# --- 6. SCRIPT-TO-STORYBOARD ANALYZER ---
def analyze_script_to_scenes(raw_script):
    sentences = [s.strip() for s in re.split(r'(?<=[.!?।])\s+|\n+', raw_script.strip()) if len(s.strip()) > 2]
    if not sentences and raw_script.strip():
        sentences = [raw_script.strip()]
    if not sentences:
        return []

    if GEMINI_API_KEY or GROQ_API_KEY:
        try:
            prompt = f"""
            Analyze these exact script sentences and assign a visual search keyword and smooth camera motion to each.
            Do NOT alter the 'text' field.
            Sentences: {json.dumps(sentences)}
            Return ONLY a JSON array:
            [
              {{
                "text": "exact sentence",
                "search_term": "1-2 word English visual noun (e.g. 'brain', 'coding laptop', 'clock', 'city night')",
                "motion": "zoom_in" | "zoom_out" | "pan_right" | "pan_left"
              }}
            ]
            """
            raw_text = call_ai_with_fallback(prompt)
            clean = raw_text.removeprefix("```json").removesuffix("```").strip()
            parsed = json.loads(clean)
            if isinstance(parsed, list) and len(parsed) == len(sentences):
                return parsed
        except Exception:
            pass

    motions = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
    scenes = []
    for idx, s in enumerate(sentences):
        words = [w for w in re.sub(r'[^a-zA-Z\s]', '', s).split() if len(w) > 3]
        kw = " ".join(words[:2]) if words else "abstract technology"
        scenes.append({"text": s, "search_term": kw, "motion": motions[idx % len(motions)]})
    return scenes

# --- 7. TTS + EXACT WORD TIMESTAMPS ---
from gtts import gTTS

# --- 7. RESILIENT TTS + WORD TIMESTAMPS (EDGE-TTS WITH RETRY + GTTS FALLBACK) ---
async def synthesize_scene_audio(text, voice, rate, out_mp3):
    # 1. Try Edge-TTS up to 2 times (gives exact WordBoundary timestamps)
    for attempt in range(2):
        try:
            comm = edge_tts.Communicate(text, voice, rate=rate)
            words = []
            with open(out_mp3, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        st_ms = chunk["offset"] // 10000
                        dur_ms = chunk["duration"] // 10000
                        words.append({"word": chunk["text"], "start": st_ms, "end": st_ms + max(dur_ms, 160)})
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 500:
                return words
        except Exception:
            await asyncio.sleep(1.0)

    # 2. Automatic Fallback: gTTS (Never blocked by datacenter IPs)
    lang_code = "hi" if voice.startswith("hi-") else "en"
    tld_code = "co.in" if "-IN" in voice else "com"
    tts = gTTS(text=text, lang=lang_code, tld=tld_code, slow=False)
    tts.save(out_mp3)
    return []  # Empty list triggers automatic proportional word-timing sync in produce_video

# --- 8. KARAOKE ACTIVE-WORD .ASS SUBTITLES ---
def build_pro_ass_captions(all_words, ass_path, width, height, theme, is_vertical):
    subs = pysubs2.SSAFile()
    subs.info["PlayResX"] = str(width)
    subs.info["PlayResY"] = str(height)

    style = pysubs2.SSAStyle()
    style.fontname = "DejaVu Sans"
    style.fontsize = int(width * 0.058) if is_vertical else int(width * 0.040)
    style.bold = True
    style.alignment = 2
    style.marginv = int(height * 0.21) if is_vertical else int(height * 0.10)
    style.outline = 6
    style.shadow = 3

    if "Yellow" in theme:
        base_hex, hi_hex = r"\c&HFFFFFF&", r"\c&H00E6FF&"
        style.outlinecolor = pysubs2.Color(0, 0, 0)
        style.backcolor = pysubs2.Color(0, 0, 0, 170)
        style.borderstyle = 3
        style.outline = 12
    elif "Cyber" in theme:
        base_hex, hi_hex = r"\c&HFFFFFF&", r"\c&HFFF000&"
        style.outlinecolor = pysubs2.Color(15, 10, 35)
        style.borderstyle = 1
    else:
        base_hex, hi_hex = r"\c&HE5E7EB&", r"\c&HFFFFFF&"
        style.outlinecolor = pysubs2.Color(0, 0, 0)
        style.backcolor = pysubs2.Color(0, 0, 0, 180)
        style.borderstyle = 3
        style.outline = 10

    subs.styles["ProCap"] = style

    idx = 0
    while idx < len(all_words):
        chunk = all_words[idx:idx+3]
        for active_i, active_w in enumerate(chunk):
            ev_start = active_w["start"]
            ev_end = chunk[active_i + 1]["start"] if active_i + 1 < len(chunk) else active_w["end"]
            if ev_end <= ev_start:
                ev_end = ev_start + 150

            parts = []
            for j, w in enumerate(chunk):
                token = w["word"].upper()
                if j == active_i:
                    parts.append(r"{" + hi_hex + r"\fscx108\fscy108}" + token + r"{\fscx100\fscy100}")
                else:
                    parts.append(r"{" + base_hex + r"}" + token)

            subs.events.append(pysubs2.SSAEvent(start=ev_start, end=ev_end, text=" ".join(parts), style="ProCap"))
        idx += 3

    subs.save(ass_path)

# --- 9. VISUAL GENERATOR ---
def fetch_scene_visual(args):
    idx, search_term, width, height, img_path, use_stock = args
    if use_stock and search_term:
        try:
            headers = {"User-Agent": "ClipForgeStudio/1.0 (https://github.com)"}
            url = (
                "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
                f"&gsrsearch={urllib.parse.quote(search_term)}&gsrnamespace=6&gsrlimit=6"
                "&prop=imageinfo&iiprop=url|mime&iiurlwidth=1280&format=json"
            )
            data = requests.get(url, headers=headers, timeout=12).json()
            pages = list(data.get("query", {}).get("pages", {}).values())
            random.shuffle(pages)
            for p in pages:
                info = p.get("imageinfo", [{}])[0]
                img_url = info.get("thumburl") or info.get("url")
                if info.get("mime") in ("image/jpeg", "image/png") and img_url:
                    raw = requests.get(img_url, headers=headers, timeout=15).content
                    img = Image.open(BytesIO(raw)).convert("RGB")
                    t_ratio, i_ratio = width / height, img.width / img.height
                    if i_ratio > t_ratio:
                        nw = int(img.height * t_ratio)
                        img = img.crop(((img.width - nw)//2, 0, (img.width + nw)//2, img.height))
                    else:
                        nh = int(img.width / t_ratio)
                        img = img.crop((0, (img.height - nh)//2, img.width, (img.height + nh)//2))
                    img = img.resize((width, height), Image.Resampling.LANCZOS)
                    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 75))
                    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
                    img.save(img_path, quality=92)
                    return img_path
        except Exception:
            pass

    palettes = [
        ((11, 15, 25), (30, 58, 138), (56, 189, 248)),
        ((17, 12, 28), (88, 28, 135), (192, 132, 252)),
        ((10, 22, 22), (17, 94, 89), (45, 212, 191)),
        ((24, 14, 20), (136, 19, 55), (251, 113, 133)),
    ]
    c1, c2, accent = palettes[idx % len(palettes)]
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        r = y / height
        draw.line([(0, y), (width, y)], fill=tuple(int(c1[k]*(1-r) + c2[k]*r) for k in range(3)))
    for x in range(0, width, 100):
        draw.line([(x, 0), (x, height)], fill=accent, width=1)
    for y in range(0, height, 100):
        draw.line([(0, y), (width, y)], fill=accent, width=1)
    img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    img.save(img_path, quality=92)
    return img_path

# --- 10. CLOUD-SAFE SMOOTH CLIP RENDERER ---
def render_effect_clip(args):
    idx, img_path, dur, motion_type, out_mp4, width, height = args
    fps = 30
    frames = int(dur * fps) + 10

    motion_map = {
        "zoom_in": f"z='1.0+0.08*(on/{frames})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "zoom_out": f"z='1.08-0.08*(on/{frames})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "pan_right": f"z='1.08':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)'",
        "pan_left": f"z='1.08':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)'",
    }
    expr = motion_map.get(motion_type, motion_map["zoom_in"])
    up_w, up_h = int(width * 1.5), int(height * 1.5)

    vf = (
        f"scale={up_w}:{up_h}:flags=lanczos,"
        f"zoompan={expr}:d={frames}:s={width}x{height}:fps={fps},"
        f"eq=contrast=1.06:saturation=1.12,vignette=PI/5"
    )
    subprocess.run([
        FFMPEG_EXE, "-y", "-loop", "1", "-i", img_path,
        "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
        "-threads", "2", "-t", f"{dur:.3f}", "-pix_fmt", "yuv420p", out_mp4
    ], capture_output=True, check=True)
    return out_mp4

# --- 11. FULL PRODUCTION RENDER PIPELINE ---
async def produce_video(work_dir, scenes, voice, rate, width, height, is_vertical, cap_theme, use_stock, add_bar, bgm_bytes):
    tts_results = []
    for i, s in enumerate(scenes):
        res_words = await synthesize_scene_audio(s["text"], voice, rate, os.path.join(work_dir, f"a_{i}.mp3"))
        tts_results.append(res_words)
        await asyncio.sleep(0.25)

    durations, all_words, offset_ms = [], [], 0
    for i, s in enumerate(scenes):
        dur = MP3(os.path.join(work_dir, f"a_{i}.mp3")).info.length + 0.15
        durations.append(dur)
        w_list = tts_results[i]
        if not w_list:
            tokens = s["text"].split()
            step = int((dur * 1000) / max(len(tokens), 1))
            for k, tok in enumerate(tokens):
                all_words.append({"word": tok, "start": offset_ms + k*step, "end": offset_ms + (k+1)*step})
        else:
            for w in w_list:
                all_words.append({"word": w["word"], "start": offset_ms + w["start"], "end": offset_ms + w["end"]})
        offset_ms += int(dur * 1000)

    img_tasks = [(i, s["search_term"], width, height, os.path.join(work_dir, f"img_{i}.jpg"), use_stock) for i, s in enumerate(scenes)]
    with ThreadPoolExecutor(max_workers=2) as ex:
        img_paths = list(ex.map(fetch_scene_visual, img_tasks))

    clip_tasks = [(i, img_paths[i], durations[i], s["motion"], os.path.join(work_dir, f"clip_{i}.mp4"), width, height) for i, s in enumerate(scenes)]
    with ThreadPoolExecutor(max_workers=1) as ex:
        clips = list(ex.map(render_effect_clip, clip_tasks))

    merged_vid = os.path.join(work_dir, "merged.mp4")
    td = 0.35
    if len(clips) == 1:
        os.replace(clips[0], merged_vid)
    else:
        inputs = []
        for c in clips:
            inputs.extend(["-i", c])
        trans_pool = ["fade", "slideleft", "smoothup", "wipeleft", "circleopen"]
        f_parts, cur_off, last_v = [], durations[0] - td, "[0:v]"
        for idx in range(1, len(clips)):
            t_name = trans_pool[idx % len(trans_pool)]
            out_v = f"[v{idx}]" if idx < len(clips) - 1 else "[vout]"
            f_parts.append(f"{last_v}[{idx}:v]xfade=transition={t_name}:duration={td}:offset={max(0.1, cur_off):.3f}{out_v}")
            last_v = out_v
            cur_off += durations[idx] - td
        subprocess.run([
            FFMPEG_EXE, "-y", *inputs, "-filter_complex", ";".join(f_parts),
            "-map", "[vout]", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
            "-threads", "2", "-pix_fmt", "yuv420p", merged_vid
        ], capture_output=True, check=True)

    alist_path = os.path.join(work_dir, "alist.txt")
    with open(alist_path, "w") as f:
        for i in range(len(scenes)):
            f.write(f"file '{os.path.abspath(os.path.join(work_dir, f'a_{i}.mp3'))}'\n")
    voice_mp3 = os.path.join(work_dir, "voice.mp3")
    subprocess.run([
        FFMPEG_EXE, "-y", "-f", "concat", "-safe", "0", "-i", alist_path,
        "-af", "apad=pad_dur=0.2,loudnorm", voice_mp3
    ], capture_output=True, check=True)

    final_mp4 = os.path.join(work_dir, "ClipForge_Final.mp4")
    total_dur = max(sum(durations) - td * (len(clips) - 1), 1.0)

    vf_chain = []
    if cap_theme != "No Captions":
        ass_file = os.path.join(work_dir, "subs.ass")
        build_pro_ass_captions(all_words, ass_file, width, height, cap_theme, is_vertical)
        esc_ass = os.path.abspath(ass_file).replace("\\", "/").replace(":", "\\:")
        vf_chain.append(f"ass='{esc_ass}'")

    vf_str = ",".join(vf_chain) if vf_chain else "null"

    if add_bar:
        bar_filter = f"color=c=#FACC15@0.9:s={width}x10[bar];[v_base][bar]overlay=x='-w+(w*(t/{total_dur:.2f}))':y=0:shortest=1[v]"
    else:
        bar_filter = "[v_base]null[v]"

    if bgm_bytes:
        bgm_path = os.path.join(work_dir, "bgm.mp3")
        with open(bgm_path, "wb") as f:
            f.write(bgm_bytes)
        subprocess.run([
            FFMPEG_EXE, "-y", "-i", merged_vid, "-i", voice_mp3, "-stream_loop", "-1", "-i", bgm_path,
            "-filter_complex", f"[0:v]{vf_str}[v_base];{bar_filter};[2:a]volume=0.10[bg];[1:a][bg]amix=inputs=2:duration=first[a]",
            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
            "-threads", "2", "-c:a", "aac", "-b:a", "192k", "-shortest", final_mp4
        ], capture_output=True, check=True)
    else:
        subprocess.run([
            FFMPEG_EXE, "-y", "-i", merged_vid, "-i", voice_mp3,
            "-filter_complex", f"[0:v]{vf_str}[v_base];{bar_filter}",
            "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
            "-threads", "2", "-c:a", "aac", "-b:a", "192k", "-shortest", final_mp4
        ], capture_output=True, check=True)

    with open(final_mp4, "rb") as f:
        return f.read()

# --- 12. RENDER TRIGGER ---
if submitted:
    clean_script = script_text.strip()
    if len(clean_script) < 10:
        st.warning("Please enter at least one complete sentence (10+ characters) before generating.")
        st.stop()

    if time.time() - st.session_state.last_render_ts < 10:
        st.warning("Please wait a few seconds before starting another render.")
        st.stop()
    st.session_state.last_render_ts = time.time()

    is_vertical = "9:16" in aspect_choice
    width, height = (1080, 1920) if is_vertical else (1920, 1080)
    voice_id = VOICE_MAP[voice_choice]
    rate_str = RATE_MAP[pace_choice]
    use_stock = "Stock" in visual_source
    bgm_data = uploaded_bgm.read() if uploaded_bgm else None

    session_dir = os.path.join("workspaces", str(uuid.uuid4()))
    os.makedirs(session_dir, exist_ok=True)

    try:
        with st.status("🎬 Producing your video...", expanded=True) as status:
            st.write("1/3 • Analyzing script & building scene storyboard...")
            scenes = analyze_script_to_scenes(clean_script)
            if not scenes:
                st.warning("Could not detect valid sentences in your script. Please write full sentences.")
                st.stop()
            if len(scenes) > 12:
                scenes = scenes[:12]

            st.write(f"2/3 • Synthesizing neural voiceover & rendering {len(scenes)} smooth scenes...")
            video_bytes = asyncio.run(produce_video(
                session_dir, scenes, voice_id, rate_str, width, height,
                is_vertical, caption_theme, use_stock, show_progress_bar, bgm_data
            ))
            status.update(label="✅ Video Production Complete!", state="complete")

        st.video(video_bytes)
        st.download_button(
            "⬇️ Download Final MP4 Video",
            data=video_bytes,
            file_name="ClipForge_AI_Video.mp4",
            mime="video/mp4",
            use_container_width=True
        )
    except subprocess.CalledProcessError as e:
        st.error(f"FFmpeg Command Failed (Exit Code {e.returncode}):")
        st.code(e.stderr.decode("utf-8", errors="ignore") if e.stderr else str(e), language="text")
    except Exception as e:
        st.error(f"Exact Python Error ({type(e).__name__}): {e}")
        st.code(traceback.format_exc(), language="text")
    finally:
        shutil.rmtree(session_dir, ignore_errors=True)