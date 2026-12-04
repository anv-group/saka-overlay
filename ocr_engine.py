import os
import re
import time
import threading
from datetime import datetime
import cv2
import numpy as np
import mss
from PIL import Image, ImageDraw, ImageFont
from config import get_app_dir, get_resource_dir

# Coba import rapidocr
try:
    from rapidocr_onnxruntime import RapidOCR
    HAS_RAPIDOCR = True
except ImportError:
    HAS_RAPIDOCR = False


class OCREngine:
    def __init__(self, config=None):
        self.config = config or {}
        self._sct_local = threading.local()
        try:
            cv2.setNumThreads(1)
        except Exception:
            pass
        self.engine = self._create_rapidocr_engine() if HAS_RAPIDOCR else None
        self.templates = {}
        self.last_saved_time = 0
        self.last_saved_hash = None
        self.last_frame_gray = None
        self._last_rapid_box_gray = None
        self._last_rapid_res = None
        self._last_nobox_rapid_ts = 0.0

        app_dir = get_app_dir()
        self.unknown_dir = os.path.join(app_dir, "sample", "tidak_dikenali")
        os.makedirs(self.unknown_dir, exist_ok=True)
        self.kurang_tepat_dir = os.path.join(app_dir, "sample", "kurang_tepat")
        os.makedirs(self.kurang_tepat_dir, exist_ok=True)

        self.last_captured_image = None
        self.last_detection_result = None

        self._init_templates()

    @staticmethod
    def _create_rapidocr_engine():
        """Inisialisasi RapidOCR ringan (tanpa Cls, resolusi Det ringkas, thread dibatasi agar CPU 2-core tidak lag)."""
        r_utils = None
        orig_so = None
        try:
            import rapidocr_onnxruntime.utils as r_utils
            orig_so = r_utils.SessionOptions
            cpu_threads = max(1, min(2, os.cpu_count() or 2))

            def _tuned_session_options():
                so = orig_so()
                so.intra_op_num_threads = cpu_threads
                so.inter_op_num_threads = 1
                try:
                    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
                except Exception:
                    pass
                return so

            r_utils.SessionOptions = _tuned_session_options
        except Exception:
            r_utils = None
            orig_so = None

        try:
            return RapidOCR(
                use_angle_cls=False,
                det_model_path=None,
                det_limit_side_len=224,
            )
        except Exception:
            try:
                return RapidOCR(use_angle_cls=False)
            except Exception:
                return RapidOCR()
        finally:
            if r_utils is not None and orig_so is not None:
                r_utils.SessionOptions = orig_so

    def update_config(self, config):
        self.config = config
        self.last_frame_gray = None
        self._last_rapid_box_gray = None
        self._last_rapid_res = None
        self._last_nobox_rapid_ts = 0.0

    def _init_templates(self):
        """Memuat template huruf terkalibrasi dari assets/ocr_templates.npz, atau membangun dari sample/1 & sample/2."""
        res_dir = get_resource_dir()
        cache_path = os.path.join(res_dir, "assets", "ocr_templates.npz")
        if os.path.exists(cache_path):
            try:
                with np.load(cache_path, allow_pickle=False) as data:
                    for ch in data.files:
                        self.templates[str(ch).upper()] = data[ch]
                if self.templates:
                    self._build_template_matrix()
                    return
            except Exception as e:
                print(f"[!] Gagal memuat cache template {cache_path}: {e}")
                self.templates.clear()

        sample_dir = os.path.join(res_dir, "sample")

        # 1. Muat dari sample/1 (A, F, G, I, K, L, M, N, O, P, Q, R, S, T, Y)
        p1 = os.path.join(sample_dir, "1")
        if os.path.exists(p1):
            for f in os.listdir(p1):
                if not f.endswith(".png"):
                    continue
                ch = os.path.splitext(f)[0].upper()
                im = cv2.imread(os.path.join(p1, f), cv2.IMREAD_GRAYSCALE)
                if im is None:
                    continue
                g = self._extract_glyph_from_single(im)
                if g is not None:
                    self.templates[ch] = g

        # 2. Muat C, D, E, J, U, X, H dari sample/2
        p2 = os.path.join(sample_dir, "2")
        if os.path.exists(p2):
            self._add_from_split(p2, "CI.png", ("C", "I"))
            self._add_from_split(p2, "DA.png", ("D", "A"))
            self._add_from_split(p2, "EX.png", ("E", "X"))
            self._add_from_split(p2, "JI.png", ("J", "I"))
            self._add_from_split(p2, "UH.png", ("U", "H"))
            self._add_from_split(p2, "NG.png", ("N", "G"))

        # 3. Buat template huruf yang belum ada (B, C, V, W, Z) menggunakan font sistem
        all_letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        missing = [c for c in all_letters if c not in self.templates]
        if missing:
            self._generate_synthetic_templates(missing)

        self._build_template_matrix()

    def _build_template_matrix(self):
        """Precompute matriks template ternormalisasi (N x 784) untuk vectorized NCC."""
        chars = []
        vecs = []
        for ch, tmpl in self.templates.items():
            if ch == "I":
                continue
            v = tmpl.astype(np.float32).ravel()
            v -= v.mean()
            norm = float(np.linalg.norm(v))
            if norm > 1e-6:
                v /= norm
                chars.append(ch)
                vecs.append(v)
        self._tmpl_chars = chars
        self._tmpl_matrix = np.vstack(vecs) if vecs else np.empty((0, 784), dtype=np.float32)

    def _extract_glyph_from_single(self, img_gray):
        _, thresh = cv2.threshold(img_gray, 180, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        c = max(cnts, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(c)
        wb = img_gray[y+6:y+h-6, x+6:x+w-6]
        if wb.size == 0:
            return None
        _, bin_w = cv2.threshold(wb, 130, 255, cv2.THRESH_BINARY_INV)
        ty, tx = np.where(bin_w > 0)
        if len(ty) == 0:
            return None
        crop = bin_w[ty.min():ty.max()+1, tx.min():tx.max()+1]
        return cv2.resize(crop, (28, 28), interpolation=cv2.INTER_AREA)

    def _add_from_split(self, p2, f_name, chs):
        fpath = os.path.join(p2, f_name)
        if not os.path.exists(fpath):
            return
        im = cv2.imread(fpath, cv2.IMREAD_GRAYSCALE)
        if im is None:
            return
        _, th = cv2.threshold(im, 180, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return
        c = max(cnts, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(c)
        wb = im[y+6:y+h-6, x+6:x+w-6]
        if wb.size == 0:
            return
        _, bin_w = cv2.threshold(wb, 130, 255, cv2.THRESH_BINARY_INV)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(bin_w)
        comps = [(stats[i, 0], i) for i in range(1, n) if stats[i, 4] > 30 and stats[i, 3] > 10]
        comps.sort()
        if len(comps) == 2:
            for idx, (_, comp_idx) in enumerate(comps):
                ch = chs[idx]
                if ch not in self.templates:
                    mask = (lab == comp_idx).astype(np.uint8) * 255
                    ty, tx = np.where(mask > 0)
                    if len(ty) > 0:
                        crop = mask[ty.min():ty.max()+1, tx.min():tx.max()+1]
                        self.templates[ch] = cv2.resize(crop, (28, 28), interpolation=cv2.INTER_AREA)

    def _generate_synthetic_templates(self, letters):
        """Merender huruf yang belum ada sampelnya menggunakan font Windows"""
        font_path = r"C:\Windows\Fonts\arialbd.ttf"
        if not os.path.exists(font_path):
            font_path = r"C:\Windows\Fonts\segoeuib.ttf"
        if not os.path.exists(font_path):
            return

        font = ImageFont.truetype(font_path, 34)
        for ch in letters:
            canvas = Image.new("L", (50, 50), color=0)
            d = ImageDraw.Draw(canvas)
            bbox = d.textbbox((0, 0), ch, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            ox = (50 - tw) // 2 - bbox[0]
            oy = (50 - th) // 2 - bbox[1]
            d.text((ox, oy), ch, fill=255, font=font)
            arr = np.array(canvas)
            ty, tx = np.where(arr > 0)
            if len(ty) > 0:
                crop = arr[ty.min():ty.max()+1, tx.min():tx.max()+1]
                self.templates[ch] = cv2.resize(crop, (28, 28), interpolation=cv2.INTER_AREA)

    def _match_single_crop(self, crop, orig_w):
        """
        Mencocokkan satu potongan huruf dengan template dan mengembalikan:
        (best_char, confidence_score, alternatives_list)
        """
        h_c, w_c = crop.shape
        # Huruf 'I' di font Roblox adalah garis lurus tipis (rasio lebar/tinggi <= 0.42)
        if h_c >= 10 and (orig_w / max(1, h_c)) <= 0.42:
            return "I", 0.99, []

        norm_img = cv2.resize(crop, (28, 28), interpolation=cv2.INTER_AREA)
        if self._tmpl_matrix.shape[0] > 0:
            v = norm_img.astype(np.float32).ravel()
            v -= v.mean()
            v_norm = float(np.linalg.norm(v))
            if v_norm > 1e-6:
                sims = self._tmpl_matrix @ (v / v_norm)
                order = np.argsort(sims)[::-1]
                best_ch = self._tmpl_chars[int(order[0])]
                best_score = float(sims[int(order[0])])
                alternatives = [
                    self._tmpl_chars[int(idx)]
                    for idx in order[1:4]
                    if float(sims[int(idx)]) > 0.52 and self._tmpl_chars[int(idx)] != best_ch
                ]
            else:
                best_ch, best_score, alternatives = "I", 0.0, []
        else:
            scores = {}
            for ch, tmpl in self.templates.items():
                if ch == "I":
                    continue
                score = cv2.matchTemplate(norm_img, tmpl, cv2.TM_CCOEFF_NORMED)[0][0]
                scores[ch] = float(score)
            sorted_scores = sorted(scores.items(), key=lambda item: item[1], reverse=True)
            best_ch, best_score = sorted_scores[0]
            alternatives = [ch for ch, s in sorted_scores[1:4] if s > 0.52 and ch != best_ch]

        # ----------------- Aturan Disambiguasi Fitur Struktur -----------------
        # 1. Pembeda B vs D vs E vs O vs U:
        # Huruf B, D, dan E sama-sama memiliki garis vertikal tebal lurus di 4 kolom kiri serta bagian atas DAN bawah tertutup
        if best_ch in ["O", "D", "B", "E"] or any(k in alternatives for k in ["D", "B", "E"]):
            h, w = crop.shape
            left_mean = crop[:, :4].mean()
            top_center = crop[:6, int(w*0.3):int(w*0.7)].mean()
            bot_center = crop[-6:, int(w*0.3):int(w*0.7)].mean()
            # F tidak memiliki palang bawah horizontal (bot_center < 60)
            if left_mean > 190 and top_center > 120 and bot_center > 100:
                center_hole = crop[int(h*0.42):int(h*0.58), int(w*0.30):int(w*0.70)].mean()
                r_low = crop[int(h*0.65):int(h*0.85), int(w*0.75):].mean()
                if r_low < 80:
                    best_ch = "E"
                    best_score = max(best_score, 0.95)
                elif center_hole > 120:
                    best_ch = "B"
                    best_score = max(best_score, 0.95)
                else:
                    best_ch = "D"
                    best_score = max(best_score, 0.94)

        # Jika sebelumnya salah terprediksi D tapi bagian atasnya terbuka (seperti U)
        if best_ch == "D":
            top_center = crop[:6, int(crop.shape[1]*0.3):int(crop.shape[1]*0.7)].mean()
            if top_center < 80:
                best_ch = "U"

        # 2 & 3. Pembeda G vs C vs O vs Q (grid 28x28 scale-invariant agar tahan perbedaan resolusi 768p/1080p)
        if best_ch in ["O", "G", "C", "Q"]:
            ur_gap = float(norm_img[8:13, 20:].mean())
            r_stem = float(norm_img[13:21, 20:].mean())
            br_tail = float(norm_img[23:28, 19:28].mean())
            bl_low = float(norm_img[24:28, 2:11].mean())

            if ur_gap < 115.0:
                # Kanan atas terbuka -> pasti G atau C, tidak boleh tertimpa menjadi O atau Q
                if r_stem < 75.0:
                    best_ch = "C"
                    best_score = max(best_score, 0.94)
                else:
                    best_ch = "G"
                    best_score = max(best_score, 0.94)
            else:
                # Kanan atas tertutup -> O atau Q
                if br_tail > 120.0 or (h_c >= 41 and (h_c / max(1, w_c)) >= 1.15) or (bl_low < 45.0 and br_tail > 105.0):
                    best_ch = "Q"
                    best_score = max(best_score, 0.92)
                elif best_ch == "Q" and br_tail < 110.0 and bl_low > 85.0:
                    best_ch = "O"

        # 4. Pembeda W vs U (scale-invariant): U berongga di tengah & melengkung di bawah; W punya puncak tengah & rasio lebar >= 1.02
        if best_ch in ["U", "W"]:
            h, w = crop.shape
            mid_peak = crop[int(h*0.25):int(h*0.65), int(w*0.42):int(w*0.58)].mean()
            bot_mid = crop[int(h*0.70):, int(w*0.42):int(w*0.58)].mean()
            if mid_peak < 25 and bot_mid > 80:
                best_ch = "U"
                best_score = max(best_score, 0.94)
            elif (orig_w / max(1, h)) >= 1.02 and mid_peak > 40:
                best_ch = "W"
                best_score = max(best_score, 0.92)

        return best_ch, best_score, alternatives

    def _get_sct(self):
        """Mengembalikan instance mss per-thread agar aman dipakai di QThread worker Windows."""
        sct = getattr(self._sct_local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._sct_local.sct = sct
        return sct

    def capture_screen_area(self, area):
        """Mengambil screenshot dari area layar ROI"""
        bbox = {
            "top": int(area["top"]),
            "left": int(area["left"]),
            "width": int(area["width"]),
            "height": int(area["height"])
        }
        sct_img = self._get_sct().grab(bbox)
        img_np = np.asarray(sct_img)
        img_bgr = cv2.cvtColor(img_np, cv2.COLOR_BGRA2BGR)
        return img_bgr

    def auto_save_unknown(self, img_bgr, detected_text, confidence):
        """Menyimpan screenshot ke folder sample/tidak_dikenali jika keyakinan rendah"""
        now = time.time()
        # Batasi penyimpanan maksimal 1 gambar per 1.5 detik
        if now - self.last_saved_time < 1.5:
            return None

        # Cek apakah gambar berbeda dari sebelumnya untuk menghindari duplikasi
        curr_hash = hash(img_bgr.tobytes()[::100])
        if curr_hash == self.last_saved_hash:
            return None

        self.last_saved_time = now
        self.last_saved_hash = curr_hash

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        label = detected_text if detected_text else "UNKNOWN"
        filename = f"{ts}_{label}_{int(confidence*100)}pct.png"
        save_path = os.path.join(self.unknown_dir, filename)

        try:
            cv2.imwrite(save_path, img_bgr)
            print(f"[!] Simpan gambar tidak yakin: {save_path}")
            return save_path
        except Exception as e:
            print(f"[!] Gagal menyimpan gambar: {e}")
            return None

    def _run_rapidocr_robust(self, box, pads=(8, 0, 20)):
        """
        Menjalankan RapidOCR dengan multi-padding adaptif:
        - pad 8: Optimal untuk font Roblox (mencegah pemotongan huruf tepi seperti GOH, GAL)
        - pad 0: Direct crop (terbaik jika padding mengaburkan batas teks seperti OXO)
        - pad 20: Margin lebar untuk kata kompak seperti DIH
        """
        best_res = None
        for pad in pads:
            if pad == 0:
                target = box
            else:
                target = cv2.copyMakeBorder(box, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=[255, 255, 255])
            res, _ = self.engine(target)
            if res:
                raw = "".join([item[1] for item in res])
                scores = [float(item[2]) for item in res]
                conf = float(np.mean(scores)) if scores else 0.8
                repl = {'0': 'O', '1': 'I', '5': 'S', '8': 'B', '|': 'I', 'l': 'I'}
                clean = "".join([repl.get(c, c) for c in raw.upper()])
                clean = re.sub(r'[^A-Z]', '', clean)
                # Early exit jika kata 3 huruf atau kata valid panjang dengan confidence tinggi
                if (len(clean) == 3 and conf >= 0.50) or (len(clean) >= 2 and conf >= 0.65):
                    return clean, conf
                if best_res is None or len(clean) > len(best_res[0]) or (len(clean) == len(best_res[0]) and conf > best_res[1]):
                    best_res = (clean, conf)
        return best_res if best_res else ("", 0.0)

    def recognize_game_prompt(self, img_bgr, auto_save=True, gray=None):
        """
        Mendeteksi teks awalan dengan mengembalikan:
        dict: {
            'text': str,
            'confidence': float,
            'is_low_confidence': bool,
            'alternatives': list,
            'saved_path': str or None
        }
        """
        if gray is None:
            gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        
        # Cari kontur kotak putih di dalam gambar
        _, thresh = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        best_c = max(cnts, key=cv2.contourArea) if cnts else None
        # Jika tidak ada kotak putih sama sekali dan area gelap/seragam, hindari menjalankan RapidOCR
        if best_c is None and (int(gray.max()) < 75 or float(gray.std()) < 16.0):
            return {
                "text": "",
                "confidence": 0.0,
                "is_low_confidence": False,
                "alternatives": [],
                "saved_path": None
            }

        # Jika kotak terpotong (bh < 44 dan < 58% tinggi ROI) karena gradient/shading atas tombol Roblox
        if best_c is not None:
            bx, by, bw, bh = cv2.boundingRect(best_c)
            if bh < 44 and bh < int(img_bgr.shape[0] * 0.58):
                _, thresh_low = cv2.threshold(gray, 145, 255, cv2.THRESH_BINARY)
                cnts_low, _ = cv2.findContours(thresh_low, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if cnts_low:
                    best_low = max(cnts_low, key=cv2.contourArea)
                    lx, ly, lw, lh = cv2.boundingRect(best_low)
                    if lh > bh and lw <= max(int(bw * 1.35), bw + 12) and lh <= int(img_bgr.shape[0] * 0.95):
                        best_c = best_low

        box = img_bgr
        box_gray = gray
        has_white_box = False
        if best_c is not None:
            area = cv2.contourArea(best_c)
            if area > 300:
                has_white_box = True
                x, y, w, h = cv2.boundingRect(best_c)
                y0, y1 = max(0, y + 1), min(img_bgr.shape[0], y + h - 1)
                x0, x1 = max(0, x), min(img_bgr.shape[1], x + w)
                box = img_bgr[y0:y1, x0:x1]
                box_gray = gray[y0:y1, x0:x1]

        bh, bw = box_gray.shape

        if bh > 12 and bw > 12:
            wb = box_gray[max(1, int(bh*0.1)):bh-max(1, int(bh*0.1)), max(1, int(bw*0.06)):bw-max(1, int(bw*0.06))]
            _, bin_w = cv2.threshold(wb, 130, 255, cv2.THRESH_BINARY_INV)
            n, lab, stats, _ = cv2.connectedComponentsWithStats(bin_w)
            comps = [(stats[i, 0], stats[i, 2], i) for i in range(1, n) if stats[i, 4] > 25 and stats[i, 3] > 10]
            comps.sort()

            # Jika comps pendek (terpotong vertikal karena shading lokal), coba Otsu di dalam wb
            if len(comps) == 0 or all(stats[c[2], 3] < 18 for c in comps):
                _, bin_w = cv2.threshold(wb, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
                n, lab, stats, _ = cv2.connectedComponentsWithStats(bin_w)
                comps = [(stats[i, 0], stats[i, 2], i) for i in range(1, n) if stats[i, 4] > 25 and stats[i, 3] > 10]
                comps.sort()

            # Jika kotak putih kosong tanpa komponen karakter sama sekali, langsung return kosong (hindari RapidOCR 4x)
            if len(comps) == 0:
                return {
                    "text": "",
                    "confidence": 0.0,
                    "is_low_confidence": False,
                    "alternatives": [],
                    "saved_path": None
                }

            # Slicing cerdas untuk huruf yang bersentuhan (misal 'KA' di 'KAR' atau 'AKAN')
            if len(comps) < 4 and any(48 <= c[1] <= 68 for c in comps):
                split_comps = []
                for c in comps:
                    cx, cw, idx = c[0], c[1], c[2]
                    if 48 <= cw <= 68:
                        sx, sy, sw, sh = int(stats[idx, 0]), int(stats[idx, 1]), int(stats[idx, 2]), int(stats[idx, 3])
                        sub_mask = (lab[sy:sy+sh, sx:sx+sw] == idx)
                        proj = np.sum(sub_mask, axis=0)
                        s_start = int(cw * 0.3)
                        s_end = int(cw * 0.7)
                        dip_rel = s_start + int(np.argmin(proj[s_start:s_end]))
                        dip_idx = sx + dip_rel
                        split_comps.append((sx, dip_rel, idx, (sx, dip_idx)))
                        split_comps.append((dip_idx, (sx + sw) - dip_idx, idx, (dip_idx, sx + sw)))
                    else:
                        split_comps.append((cx, cw, idx, None))
                comps = split_comps

            # Tentukan apakah 1, 2, atau 3+ huruf terpisah bersih
            # Catatan: Huruf 'W' memiliki lebar hingga 43px, 'M' hingga 38px.
            is_separated = False
            if len(comps) in [1, 2] and all(c[1] < 48 for c in comps):
                is_separated = True
            elif len(comps) >= 3 and all(c[1] < 48 for c in comps):
                is_separated = True

            if is_separated:
                chars = []
                scores = []
                alts = []
                for c in comps:
                    idx = c[2]
                    sx, sy, sw, sh = int(stats[idx, 0]), int(stats[idx, 1]), int(stats[idx, 2]), int(stats[idx, 3])
                    if len(c) >= 4 and c[3] is not None:
                        x0, x1 = c[3]
                        sub = (lab[sy:sy+sh, x0:x1] == idx)
                        rows = np.any(sub, axis=1)
                        cols = np.any(sub, axis=0)
                        if np.any(rows) and np.any(cols):
                            r0, r1 = np.where(rows)[0][[0, -1]]
                            c0, c1 = np.where(cols)[0][[0, -1]]
                            crop = sub[r0:r1+1, c0:c1+1].astype(np.uint8) * 255
                        else:
                            crop = None
                    else:
                        crop = (lab[sy:sy+sh, sx:sx+sw] == idx).astype(np.uint8) * 255
                    if crop is not None and crop.size > 0:
                        ch, score, alt = self._match_single_crop(crop, crop.shape[1])
                        chars.append(ch)
                        scores.append(score)
                        alts.extend(alt)
                
                text = "".join(chars)
                conf = float(np.mean(scores)) if scores else 0.5
                # Jika 3 atau 4 huruf, pastikan rata-rata confidence template matching tinggi (>= 0.75)
                # agar jika ambigu tetap dapat beralih ke RapidOCR
                if len(text) in [1, 2] or (len(text) >= 3 and conf >= 0.75):
                    is_low = conf < 0.65
                    saved_path = self.auto_save_unknown(img_bgr, text, conf) if (auto_save and is_low) else None
                    return {
                        "text": text,
                        "confidence": conf,
                        "is_low_confidence": is_low,
                        "alternatives": list(set(alts)),
                        "saved_path": saved_path
                    }

        # Kasus 3 huruf atau huruf menempel / kotak lebar: Gunakan RapidOCR multi-padding
        if self.engine:
            if (
                self._last_rapid_box_gray is not None
                and self._last_rapid_res is not None
                and self._last_rapid_box_gray.shape == box_gray.shape
            ):
                bdiff = cv2.absdiff(box_gray, self._last_rapid_box_gray)
                _, bdiff_bin = cv2.threshold(bdiff, 25, 255, cv2.THRESH_BINARY)
                if cv2.countNonZero(bdiff_bin) < 8:
                    cached = dict(self._last_rapid_res)
                    cached["saved_path"] = None
                    return cached

            # Saat tidak ada kotak putih terdeteksi (mis. lobi / giliran lawan dengan latar 3D bergerak),
            # batasi RapidOCR fallback ke 1 pass & cooldown 0.40s agar CPU low-end tidak 100%.
            if not has_white_box and auto_save:
                now_ts = time.monotonic()
                if (now_ts - self._last_nobox_rapid_ts) < 0.40:
                    return {
                        "text": "",
                        "confidence": 0.0,
                        "is_low_confidence": False,
                        "alternatives": [],
                        "saved_path": None
                    }
                self._last_nobox_rapid_ts = now_ts

            pads = (8, 0, 20) if has_white_box else (8,)
            text, conf = self._run_rapidocr_robust(box, pads=pads)
            if text:
                is_low = conf < 0.48
                saved_path = self.auto_save_unknown(img_bgr, text, conf) if (auto_save and is_low) else None
                res = {
                    "text": text,
                    "confidence": conf,
                    "is_low_confidence": is_low,
                    "alternatives": [],
                    "saved_path": saved_path
                }
                self._last_rapid_box_gray = box_gray.copy()
                self._last_rapid_res = dict(res)
                return res

            self._last_rapid_box_gray = box_gray.copy()
            self._last_rapid_res = {
                "text": "",
                "confidence": 0.0,
                "is_low_confidence": True,
                "alternatives": [],
                "saved_path": None
            }

        # Fallback jika OCR kosong
        saved_path = self.auto_save_unknown(img_bgr, "EMPTY", 0.0) if auto_save else None
        return {
            "text": "",
            "confidence": 0.0,
            "is_low_confidence": True,
            "alternatives": [],
            "saved_path": saved_path
        }

    def save_to_kurang_tepat(self, img_bgr=None, detected_text=None, confidence=None, correct_text=None):
        """
        Menyimpan screenshot ROI/kotak ke folder sample/kurang_tepat secara manual.
        Bisa dipanggil saat spectate/main ketika deteksi salah meskipun confidence tinggi.
        """
        target_img = img_bgr if img_bgr is not None else self.last_captured_image
        if target_img is None:
            area = self.config.get("screen_area")
            if area:
                target_img = self.capture_screen_area(area)
                self.last_captured_image = target_img

        if target_img is None:
            return None

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        label = (detected_text or (self.last_detection_result.get("text") if self.last_detection_result else "") or "UNKNOWN").upper()
        
        if confidence is None and self.last_detection_result:
            confidence = self.last_detection_result.get("confidence", 1.0)
            
        conf_str = f"{int(confidence*100)}pct" if confidence is not None else "manual"
        
        if correct_text and correct_text.strip():
            corr_clean = re.sub(r'[^A-Z]', '', correct_text.upper().strip())
            filename = f"{ts}_{label}_seharusnya_{corr_clean}_{conf_str}.png"
        else:
            filename = f"{ts}_{label}_{conf_str}.png"

        save_path = os.path.join(self.kurang_tepat_dir, filename)
        try:
            cv2.imwrite(save_path, target_img)
            print(f"[!] Simpan manual ke kurang_tepat: {save_path}")
            return save_path
        except Exception as e:
            print(f"[!] Gagal menyimpan ke kurang_tepat: {e}")
            return None

    def scan_once(self):
        """Mengambil screenshot 1x dan mengembalikan info deteksi lengkap"""
        area = self.config.get("screen_area")
        if not area:
            return {"text": "", "confidence": 0.0, "is_low_confidence": False, "alternatives": []}
        bbox = {
            "top": int(area["top"]),
            "left": int(area["left"]),
            "width": int(area["width"]),
            "height": int(area["height"])
        }
        sct_img = self._get_sct().grab(bbox)
        img_bgra = np.asarray(sct_img)

        # Fast frame-diff check langsung dari BGRA -> GRAY sebelum konversi BGR
        gray = cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2GRAY)
        if (
            getattr(self, "last_frame_gray", None) is not None
            and self.last_frame_gray.shape == gray.shape
            and self.last_detection_result is not None
            and self.last_captured_image is not None
        ):
            diff = cv2.absdiff(gray, self.last_frame_gray)
            # Hitung piksel yang berubah nyata (> 25 intensitas) agar perubahan huruf tipis (misal I -> L) tetap terdeteksi
            _, diff_bin = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
            if cv2.countNonZero(diff_bin) < 12:
                return self.last_detection_result

        self.last_frame_gray = gray
        img_bgr = cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2BGR)
        self.last_captured_image = img_bgr

        res = self.recognize_game_prompt(img_bgr, gray=gray)
        self.last_detection_result = res
        return res
