# Spesifikasi Desain: Release Build Portabel (`.exe`) & Optimasi Ukuran Unduhan

> Dokumen ini merupakan hasil sesi brainstorming desain untuk mendistribusikan **SAKA Overlay** sebagai release build Windows portabel yang ringan tanpa mengharuskan pengguna menginstal Python.

---

## 1. Ringkasan Pemahaman (Understanding Summary)

- **Apa yang dibangun:** Paket rilis Windows portabel berbasis PyInstaller `--onedir` (`SAKA-Overlay.exe`) yang dikemas dalam arsip `.zip` (`SAKA-Overlay-win64.zip`), dengan auto-updater dinonaktifkan khusus pada mode build rilis.
- **Alasan:** Mengurangi beban unduhan awal pengguna akhir (dari ~175 MB instalasi `pip` penuh menjadi arsip `.zip` terkompresi yang hanya menyertakan DLL Qt & OpenCV yang benar-benar dipakai) dan menghilangkan kebutuhan instalasi Python.
- **Target pengguna:** Pengguna akhir Windows 10/11 64-bit (`SAKA-Overlay.exe`) sekaligus developer/pengguna source (`python main.py` / `run.bat` + `pip install -r requirements.txt` tetap berfungsi normal).
- **Batasan utama:**
  - Tetap mempertahankan UI `PySide6-Essentials` dan engine OCR `RapidOCR` dengan akurasi benchmark **92/92 (100%)**.
  - File data pengguna (`kamus_custom.csv`, `whitelist.csv`, `blacklist.csv`, `config.json`, `db_cache.json`, `sample/tidak_dikenali/`, `sample/kurang_tepat/`) harus tetap bisa ditulis/diedit di sebelah `.exe`.
  - Fitur auto-updater dimatikan pada build rilis (`sys.frozen`).
- **Non-goals:**
  - Tidak menulis ulang UI ke Tkinter/web UI.
  - Tidak mengganti `RapidOCR` dengan engine OCR lain.
  - Tidak membangun mekanisme auto-updater binary `.exe` pada tahap ini.

---

## 2. Asumsi & Kebutuhan Non-Fungsional

- **Platform target:** Windows 10/11 64-bit (`win_amd64`), kompatibel dengan instalasi source Python 3.10–3.13.
- **Performa:** Mode `--onedir` dipilih agar startup instan tanpa ekstraksi ulang ke `%TEMP%` seperti `--onefile`, serta tidak memperlambat runtime OCR maupun UI.
- **Keandalan & Keamanan:** Seluruh data user yang dapat ditulis dipisahkan dari `_internal/` agar aman dari pembatasan akses direktori internal PyInstaller dan mudah di-backup sebelum upgrade manual ke versi rilis baru.
- **Pemeliharaan:** Rilis baru hanya dibuat saat ada milestone/perbaikan penting untuk pengguna (melalui `saka_overlay.spec` + `build_release.bat`, dan opsional GitHub Actions pada tag `v*`).

---

## 3. Decision Log

| # | Keputusan | Alternatif yang Dipertimbangkan | Alasan Pemilihan |
|---|---|---|---|
| 1 | **Distribusi PyInstaller `--onedir` (`.exe` dalam `.zip`)** | Pin versi `requirements.txt` (~157 MB), split opsional `RapidOCR` (~145 MB), Portable Embedded Python ZIP | Mengurangi ukuran download paling signifikan (~85–115 MB ZIP perkiraan) dan menghilangkan keharusan install Python bagi user awam, sambil tetap mempertahankan startup cepat. |
| 2 | **Auto-updater dinonaktifkan saat `sys.frozen`** | Tetap aktifkan updater Git/ZIP, atau bangun binary self-updater | `updater.py` saat ini berbasis `git pull` / source ZIP yang tidak kompatibel dengan struktur binary `.exe`. |
| 3 | **Pemisahan path Resource (`_internal/`) vs Data User (sebelah `.exe`)** | Menyimpan semua file di satu folder atau di `%APPDATA%` | Menjaga struktur portabel yang sama dengan mode source sehingga file `config.json` & CSV mudah ditemukan dan di-backup. |
| 4 | **`kamus_custom.csv`, `whitelist.csv`, `blacklist.csv` tetap writable di sebelah `.exe`** | Menyimpan seluruh kamus di `_internal/` read-only | Fitur tambah/hapus kata dari UI, sinkronisasi Supabase, dan edit manual CSV harus tetap berjalan identik dengan versi source. |
| 5 | **Rilis periodik per milestone (bukan per commit)** | Otomatis rilis setiap commit | Developer tetap bekerja cepat via `python main.py` / `git pull`, sementara build `.exe` hanya diterbitkan saat ada perubahan siap-pakai. |

---

## 4. Desain Akhir

### A. Pemisahan Path (`get_resource_dir()` vs `get_app_dir()`)
- **Mode source (`not getattr(sys, "frozen", False)`):** kedua fungsi mengembalikan root direktori repo (`os.path.dirname(os.path.abspath(__file__))`).
- **Mode release build (`getattr(sys, "frozen", False)`):**
  - `get_resource_dir()` → `sys._MEIPASS` (folder `_internal/` di PyInstaller 6+):
    - `assets/` (ikon & logo)
    - `kamus_lengkap.txt`, `kamus_kbbi.txt`, `kamus_contek.txt`
    - `config.default.json`
    - `sample/1/`, `sample/2/` (template matcher)
  - `get_app_dir()` → `os.path.dirname(sys.executable)` (folder utama di sebelah `SAKA-Overlay.exe`):
    - `config.json`
    - `whitelist.csv`, `blacklist.csv`, `kamus_custom.csv`
    - `db_cache.json`
    - `sample/tidak_dikenali/`, `sample/kurang_tepat/`

### B. Pemangkasan Ukuran di `saka_overlay.spec`
- Mode `--onedir`, `console=False`, ikon `assets/logo.ico`.
- **Exclude modul Qt yang tidak dipakai:** `PySide6.QtQuick`, `PySide6.QtQuickControls2`, `PySide6.QtQuickWidgets`, `PySide6.QtQml`, `PySide6.QtDesigner`, `PySide6.QtHelp`, `PySide6.QtSql`, `PySide6.QtOpenGL`, `PySide6.QtOpenGLWidgets`, `PySide6.QtPrintSupport`, `PySide6.QtTest`, `PySide6.QtXml`, `PySide6.QtConcurrent`, `PySide6.QtDBus`, `PySide6.QtSvg`, `PySide6.QtSvgWidgets`.
- **Filter biner berlebih:** buang `opencv_videoio_ffmpeg*.dll` serta plugin Qt yang tidak terpakai (`sqldrivers`, `qmltooling`) pada tahap `COLLECT`.
- **Sertakan data awal writable:** salin `whitelist.csv` dan `blacklist.csv` bawaan ke root folder output (sebelah `SAKA-Overlay.exe`, bukan ke `_internal/`).

### C. Perilaku Runtime Khusus Frozen Build
- **Auto-Updater (`app_qt.py` & `tab_views_qt.py`):**
  - Saat `getattr(sys, "frozen", False)` bernilai `True`:
    - `check_updates_background()` dan `_update_poll_timer` tidak dijalankan.
    - Panel/aksi update di Tab `SYSTEM` menampilkan status nonaktif (*"Mode Rilis Portabel — Auto-update dinonaktifkan"*).
- **Dev Restart (`app_qt.py`):**
  - `restart_app()` mendeteksi `sys.frozen` untuk menjalankan ulang `[sys.executable]` (bukan `[sys.executable, main.py]`).

### D. Alur Build & Pengujian
1. `build_release.bat` menjalankan `pyinstaller --clean --noconfirm saka_overlay.spec`, menyalin CSV awal ke `dist/SAKA-Overlay/`, dan mengompresnya menjadi `dist/SAKA-Overlay-win64.zip`.
2. **Verifikasi wajib:**
   - `python test_accuracy.py` (92/92 lolos) & `python -m pytest -v` (semua unit test lolos).
   - Smoke test menjalankan `dist/SAKA-Overlay/SAKA-Overlay.exe`: verifikasi 4 tab tampil, `config.json` & CSV dapat dibuat/diedit di sebelah `.exe`, deteksi OCR 1–3 huruf berjalan, dan auto-updater nonaktif.
