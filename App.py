import streamlit as st
import json
import requests
import asyncio
import edge_tts
import os
import time
import re
import base64
import random
import urllib.parse
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip, afx
import urllib3
import numpy as np
from PIL import Image, ImageOps, ImageFilter

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


# ==========================================
# 1. HÀM XỬ LÝ LOGIC (BỘ NÃO)
# ==========================================

def get_script_from_ai(api_key, model_name, topic, user_prompt):
    url = "https://openrouter.ai/api/v1/chat/completions"
    system_rules = """
    Bạn là một hệ thống xuất dữ liệu JSON. Bạn tuyệt đối không nói chuyện, không giải thích.
    ĐỊNH DẠNG BẮT BUỘC:
    - Output phải là 1 mảng JSON. TỐI ĐA 8 ĐẾN 10 PHẦN TỬ.
    - MỖI phần tử bắt buộc phải có đúng 2 key: "text" (chứa lời thoại) và "img_prompt" (mô tả hành động/đạo cụ bằng tiếng Anh).
    """
    user_request = f"Chủ đề video: {topic}\n\nYÊU CẦU KỊCH BẢN CỦA TÔI:\n{user_prompt}"

    try:
        headers = {"Authorization": f"Bearer {api_key.strip()}", "HTTP-Referer": "http://localhost",
                   "Content-Type": "application/json"}
        data = {"model": model_name,
                "messages": [{"role": "system", "content": system_rules}, {"role": "user", "content": user_request}],
                "temperature": 0.85}
        response = requests.post(url, headers=headers, json=data, verify=False, timeout=60)
        raw_text = response.json()['choices'][0]['message']['content']
        start_idx = raw_text.find('[')
        end_idx = raw_text.rfind(']') + 1
        return json.loads(raw_text[start_idx:end_idx])
    except Exception as e:
        return f"Lỗi hệ AI Kịch bản: {str(e)}"


async def generate_voice(text, filename):
    text = text.replace("*", "").replace("#", "")
    attempt = 0
    while attempt < 5:
        try:
            communicate = edge_tts.Communicate(text, "vi-VN-NamMinhNeural", rate="+10%")
            await communicate.save(filename)
            if os.path.exists(filename) and os.path.getsize(filename) > 0: return True
        except Exception as e:
            attempt += 1;
            await asyncio.sleep(2)
    return False


def download_image_openrouter(api_key, image_model, raw_prompt, filename, style_base_prompt):
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json",
               "HTTP-Referer": "http://localhost"}
    final_prompt = f"{style_base_prompt}, {raw_prompt}, single unified vertical scene, tall portrait photography, --ar 9:16"

    data = {
        "model": image_model,
        "messages": [{"role": "user", "content": final_prompt}],
        "modalities": ["image"]
    }

    attempt = 0
    while attempt < 3:
        try:
            response = requests.post(url, headers=headers, json=data, timeout=90)
            if response.status_code == 200:
                message_data = response.json().get('choices', [{}])[0].get('message', {})
                if 'images' in message_data and len(message_data['images']) > 0:
                    img_url_string = message_data['images'][0].get('image_url', {}).get('url', '')
                    if img_url_string.startswith("data:image"):
                        base64_data = img_url_string.split(",")[1]
                        img_data = base64.b64decode(base64_data)
                        with open(filename, 'wb') as f:
                            f.write(img_data)
                        if os.path.getsize(filename) > 0: return True
                    elif img_url_string.startswith("http"):
                        img_data = requests.get(img_url_string, timeout=30).content
                        with open(filename, 'wb') as f:
                            f.write(img_data)
                        if os.path.getsize(filename) > 0: return True

                content = message_data.get('content') or ""
                b64_match = re.search(r'base64,([a-zA-Z0-9+/=]+)', content)
                if b64_match:
                    img_data = base64.b64decode(b64_match.group(1))
                    with open(filename, 'wb') as f:
                        f.write(img_data)
                    if os.path.getsize(filename) > 0: return True

                urls = re.findall(r'(https?://[^\s\)]+)', content)
                if urls:
                    img_data = requests.get(urls[0], timeout=30).content
                    with open(filename, 'wb') as f:
                        f.write(img_data)
                    if os.path.getsize(filename) > 0: return True
        except Exception as e:
            pass
        attempt += 1;
        time.sleep(3)
    return False


def download_image_pollinations(raw_prompt, filename, style_base_prompt):
    final_prompt = f"{style_base_prompt}, {raw_prompt}, vertical tall portrait"
    encoded_prompt = urllib.parse.quote(final_prompt)
    seed = random.randint(1, 1000000)
    url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1080&height=1920&nologo=true&seed={seed}"

    attempt = 0
    while attempt < 3:
        try:
            response = requests.get(url, timeout=30)
            if response.status_code == 200:
                with open(filename, "wb") as f:
                    f.write(response.content)
                if os.path.getsize(filename) > 0: return True
        except Exception as e:
            pass
        attempt += 1;
        time.sleep(2)
    return False


def format_image_to_9_16_cinematic(img_path):
    target_size = (1080, 1920)
    target_w, target_h = target_size
    try:
        with Image.open(img_path) as img:
            img_copy = img.convert('RGB')
            img_w, img_h = img_copy.size

            if img_h >= img_w * 1.5:
                if hasattr(Image, 'Resampling'):
                    final_img = ImageOps.fit(img_copy, target_size, Image.Resampling.LANCZOS)
                else:
                    final_img = ImageOps.fit(img_copy, target_size, Image.LANCZOS)
                final_img.save(img_path)
                return True

            if hasattr(Image, 'Resampling'):
                bg_img = ImageOps.fit(img_copy, target_size, Image.Resampling.LANCZOS)
            else:
                bg_img = ImageOps.fit(img_copy, target_size, Image.LANCZOS)
            bg_img = bg_img.filter(ImageFilter.GaussianBlur(radius=45))

            scale_factor = target_w / img_w
            new_img_h = int(img_h * scale_factor)
            if hasattr(Image, 'Resampling'):
                main_img = img_copy.resize((target_w, new_img_h), Image.Resampling.LANCZOS)
            else:
                main_img = img_copy.resize((target_w, new_img_h), Image.LANCZOS)

            offset = (0, (target_h - new_img_h) // 2)
            bg_img.paste(main_img, offset)

            bg_img.save(img_path)
    except Exception as e:
        print(f"Lỗi bảo toàn hình ảnh: {e}")


def add_zoom_effect(clip, zoom_ratio=0.12, direction="in"):
    w, h = clip.size

    def effect(get_frame, t):
        frame = get_frame(t)
        img = Image.fromarray(frame)

        if direction == "in":
            scale = 1.0 + zoom_ratio * (t / clip.duration)
        else:
            scale = 1.0 + zoom_ratio * (1.0 - (t / clip.duration))

        new_w, new_h = int(w * scale), int(h * scale)

        if hasattr(Image, 'Resampling'):
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        else:
            img = img.resize((new_w, new_h), Image.LANCZOS)

        left = (new_w - w) / 2
        top = (new_h - h) / 2
        right = (new_w + w) / 2
        bottom = (new_h + h) / 2
        img = img.crop((left, top, right, bottom))

        return np.array(img)

    return clip.fl(effect)


def create_final_video(script_data, bg_music_path=None, bg_volume=10, output_filename="final_video.mp4",
                       enable_zoom=True, zoom_level=12):
    clips = []
    to_close = []

    zoom_ratio_value = zoom_level / 100.0

    for i in range(len(script_data)):
        img_path = f"temp/image_{i}.jpg"
        aud_path = f"temp/audio_{i}.mp3"

        if os.path.exists(img_path) and os.path.exists(aud_path):
            try:
                format_image_to_9_16_cinematic(img_path)
                audio = AudioFileClip(aud_path)
                img_clip = ImageClip(img_path).set_duration(audio.duration)

                if img_clip.w != 1080 or img_clip.h != 1920:
                    img_clip = img_clip.resize(newsize=(1080, 1920))

                img_clip.fps = 24

                if enable_zoom:
                    zoom_dir = random.choice(["in", "out"])
                    img_clip = add_zoom_effect(img_clip, zoom_ratio=zoom_ratio_value, direction=zoom_dir)

                img_clip = img_clip.set_audio(audio)
                clips.append(img_clip)
                to_close.extend([audio, img_clip])
            except Exception as e:
                print(f"Lỗi ghép cảnh {i}: {e}")

    if clips:
        final_video = concatenate_videoclips(clips, method="compose")

        if bg_music_path and os.path.exists(bg_music_path):
            try:
                vol_factor = bg_volume / 100.0
                bg_music = AudioFileClip(bg_music_path).volumex(vol_factor)
                if bg_music.duration < final_video.duration:
                    bg_music = afx.audio_loop(bg_music, duration=final_video.duration)
                else:
                    bg_music = bg_music.subclip(0, final_video.duration)
                bg_music = bg_music.audio_fadeout(2)
                final_audio = CompositeAudioClip([final_video.audio, bg_music])
                final_video = final_video.set_audio(final_audio)
                to_close.append(bg_music)
            except Exception as e:
                print(f"Lỗi lồng nhạc: {e}")

        final_video.write_videofile(output_filename, fps=24, codec="libx264", audio_codec="aac", logger=None)

        for c in to_close:
            try:
                c.close()
            except:
                pass
        try:
            final_video.close()
        except:
            pass

        return True
    return False


# ==========================================
# 2. GIAO DIỆN STREAMLIT
# ==========================================

st.set_page_config(page_title="AI Viral Video Perfection", layout="wide", page_icon="🔥")

if not os.path.exists("temp"): os.makedirs("temp")

with st.sidebar:
    st.header("⚙️ Cấu hình API")
    or_api_key = st.text_input("OpenRouter API Key:", type="password", help="Dùng chung cho cả Kịch bản và Vẽ ảnh")
    st.divider()

    st.subheader("🧠 Chọn Họa Sĩ & Kịch Bản")
    script_model = st.selectbox("Model viết kịch bản:", ["anthropic/claude-opus-4.7", "openai/gpt-4o-mini"], index=0)
    image_model = st.text_input("Model vẽ ảnh (OpenRouter):", value="black-forest-labs/flux.2-klein-4b")
    st.divider()

    st.header("🎵 Tùy chỉnh Nhạc nền")
    uploaded_audio = st.file_uploader("Tải lên file nhạc (MP3/WAV)", type=['mp3', 'wav', 'm4a'])
    bg_volume = st.slider("Âm lượng nhạc nền (%)", min_value=0, max_value=100, value=10, step=1)
    st.divider()

    st.header("✨ Hiệu ứng Chuyển động")
    enable_zoom = st.checkbox("🔍 Bật hiệu ứng Zoom (Ken Burns)", value=True,
                              help="Tắt đi nếu bạn muốn ghép video tĩnh cho nhanh")
    zoom_level = 12
    if enable_zoom:
        zoom_level = st.slider("Mức độ Zoom (%)", min_value=1, max_value=30, value=12, step=1,
                               help="Càng cao Zoom càng mạnh. Khuyên dùng: 8-15%")
    st.divider()

    if st.button("🗑️ Xóa toàn bộ dữ liệu (Reset)"):
        st.session_state.clear()
        for f in os.listdir("temp"):
            try:
                os.remove(os.path.join("temp", f))
            except:
                pass
        st.rerun()

st.title("🎬 Viral Stickman Video - All in One")
topic_input = st.text_input("📽️ Video này nói về điều gì?")

with st.expander("🛠️ Chỉnh sửa Master Prompt Kịch bản & Ảnh"):
    default_prompt = """Bạn là chuyên gia Storytelling. Hãy viết kịch bản video viral 45s.
Cấu trúc: Hook mạnh -> Nỗi đau -> Sai lầm -> Giải pháp -> CTA. Văn phong: Sắc bén, dồn dập, lôi cuốn."""
    user_custom_prompt = st.text_area("Yêu cầu Kịch Bản:", value=default_prompt, height=120)
    default_style_prompt = "Professional 2D digital illustration, vibrant colors, clean outlines, masterpiece"
    image_style_prompt = st.text_area("Phong cách Ảnh nền:", value=default_style_prompt, height=80)

st.divider()

if st.button("🚀 XUẤT VIDEO HOÀN HẢO 1-CLICK", use_container_width=True, type="primary"):
    if not or_api_key or not topic_input:
        st.error("⚠️ Vui lòng nhập OpenRouter API Key và Chủ đề video!")
    else:
        saved_music_path = None
        if uploaded_audio is not None:
            saved_music_path = os.path.join("temp", uploaded_audio.name)
            with open(saved_music_path, "wb") as f:
                f.write(uploaded_audio.getbuffer())

        with st.status("Đang thực hiện quy trình tự động toàn phần...", expanded=True) as status:
            is_new_video = False

            # Kiểm tra xem đây là kịch bản mới hay tiếp tục kịch bản cũ
            if 'script_data' not in st.session_state or st.session_state.get('current_topic') != topic_input:
                st.write("🧠 Đang viết kịch bản 'thao túng tâm lý' mới...")
                script_data = get_script_from_ai(or_api_key, script_model, topic_input, user_custom_prompt)

                if isinstance(script_data, list):
                    st.session_state['script_data'] = script_data
                    st.session_state['current_topic'] = topic_input
                    is_new_video = True
                    # Nếu là video mới, dọn sạch rác trong thư mục temp
                    for f in os.listdir("temp"):
                        if f.startswith("audio_") or f.startswith("image_"):
                            try:
                                os.remove(os.path.join("temp", f))
                            except:
                                pass
                else:
                    st.error("Lỗi AI Kịch bản.")
                    st.stop()
            else:
                st.write("♻️ Tìm thấy kịch bản cũ! Đang khôi phục quá trình dang dở...")
                script_data = st.session_state['script_data']

            if isinstance(script_data, list):
                st.write(f"✅ Kịch bản hiện tại có {len(script_data)} cảnh.")
                progress_bar = st.progress(0)
                media_ok = True

                for i, item in enumerate(script_data):
                    if not isinstance(item, dict): continue
                    thoai = item.get('text', item.get('loi_thoai', item.get('content', '')))
                    anh_prompt = item.get('img_prompt', item.get('prompt', ''))
                    if not thoai or not anh_prompt: continue

                    a_file, i_file = f"temp/audio_{i}.mp3", f"temp/image_{i}.jpg"

                    # [TÍNH NĂNG SMART RESUME]: Kiểm tra xem file đã tồn tại chưa
                    audio_exists = os.path.exists(a_file) and os.path.getsize(a_file) > 0
                    image_exists = os.path.exists(i_file) and os.path.getsize(i_file) > 0

                    if audio_exists and image_exists and not is_new_video:
                        st.caption(f"⏩ Đã có sẵn Media cảnh {i + 1}/{len(script_data)}, tua nhanh...")
                    else:
                        st.caption(f"Đang xử lý cảnh {i + 1}/{len(script_data)}...")

                        if not asyncio.run(generate_voice(thoai, a_file)):
                            st.error(
                                f"❌ Lỗi thu âm tại cảnh {i + 1}. Mạng chập chờn. Bạn cứ bấm nút XUẤT VIDEO lần nữa để làm tiếp luôn nhé!")
                            media_ok = False;
                            break

                        success_img = download_image_openrouter(or_api_key, image_model, anh_prompt, i_file,
                                                                image_style_prompt)

                        if not success_img:
                            st.warning(f"⚠️ Họa sĩ OpenRouter bận ở cảnh {i + 1}. Tự động gọi Pollinations...")
                            success_img = download_image_pollinations(anh_prompt, i_file, image_style_prompt)

                        if not success_img:
                            st.error(
                                f"❌ Cả 2 Họa sĩ đều lỗi tại cảnh {i + 1}. Bấm lại nút XUẤT VIDEO để thử lại cảnh này!")
                            media_ok = False;
                            break

                        time.sleep(1)

                    progress_bar.progress((i + 1) / len(script_data))

                if media_ok:
                    st.write(f"🎬 Đang ghép video {'(Có áp dụng Zoom)' if enable_zoom else '(Tắt Zoom)'}...")
                    video_name = f"Video_Final_Pro.mp4"

                    if create_final_video(script_data, saved_music_path, bg_volume, video_name, enable_zoom,
                                          zoom_level):
                        status.update(label="🎉 TỰ ĐỘNG HÓA HOÀN TẤT!", state="complete")
                        st.session_state['final_video'] = video_name
                else:
                    st.error("Tiến trình tạm dừng do lỗi tải Media. (Bấm nút xuất lại để tiếp tục đoạn bị lỗi)")

if 'final_video' in st.session_state:
    st.divider()
    c1, c2 = st.columns([1, 1])
    with c1:
        st.video(st.session_state['final_video'])
        with open(st.session_state['final_video'], "rb") as f:
            st.download_button("⬇️ Tải Video Pro", f, file_name="Viral_Video_CustomMusic.mp4", mime="video/mp4")
    with c2:
        st.subheader("📜 Kịch bản đã dùng")
        for item in st.session_state.get('script_data', []):
            if isinstance(item, dict):
                thoai_hien_thi = item.get('text', item.get('loi_thoai', ''))
                if thoai_hien_thi:
                    st.write(f"- {thoai_hien_thi}")