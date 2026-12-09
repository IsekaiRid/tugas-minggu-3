# 🏃 JAGJAG – Health & Fitness Tracker

**Flet Edition | Release 1.4 RC1**

JAGJAG merupakan aplikasi *Health & Fitness Tracker* berbasis Python dan Flet yang dirancang untuk membantu pengguna memantau aktivitas fisik, merekam perjalanan menggunakan GPS, mengelola informasi kesehatan, menggunakan pendamping Kamala, serta membangun kebiasaan hidup sehat.

---

## 📌 Deskripsi Proyek

JAGJAG adalah aplikasi lintas platform yang mendukung Android dan Desktop dengan menggunakan **Python dan Flet 1.1.4** sebagai teknologi utama.

Aplikasi ini menyediakan berbagai fitur, mulai dari perekaman aktivitas berjalan secara real-time, visualisasi rute perjalanan melalui peta interaktif, informasi cuaca berdasarkan koordinat melalui Open-Meteo sebagai referensi sebelum melakukan aktivitas di luar ruangan, pengelolaan profil kesehatan, pengingat jadwal makan, hingga pendamping Kamala.

Proyek ini merupakan pengembangan lanjutan dari versi sebelumnya yang menggunakan Kivy/KivyMD. Migrasi ke Flet dilakukan untuk menghadirkan pendekatan antarmuka berbasis Flutter dengan pengalaman penggunaan yang lebih modern dan responsif.

### Informasi Proyek

| Informasi | Keterangan |
|---|---|
| Nama | JAGJAG |
| Kategori | Health & Fitness Application |
| Platform | Android & Desktop |
| Bahasa Pemrograman | Python |
| Framework | Flet 1.1.4 |
| Versi | 1.4 RC1 |
| Status | Release Candidate |

---

## 👨‍💻 Tim Developer

| Nama | Peran |
|---|---|
| Refly | Rancangan Konsep |
| Ridhwan Sulaiman Suzana | Programmer Project dan Project Manager|
| Arif | Flowchart |
| Dinarvadila | Poster |
| Ryokelviano | QA Testing APK |
| Naufal | Dokumentasi README |
| Vania Gita Puji Astuik | Editing dan Video |

---

## 🎯 Tujuan Proyek

1. Membantu pengguna merekam dan memantau aktivitas berjalan maupun olahraga secara real-time.
2. Menyediakan informasi profil pengguna beserta perhitungan indikator tubuh, seperti umur dan Indeks Massa Tubuh (IMT).
3. Mendukung kebiasaan hidup sehat melalui pengelolaan jadwal pengingat makan.
4. Menyediakan informasi cuaca dari BMKG sebagai referensi sebelum melakukan aktivitas di luar ruangan.
5. Mengembangkan aplikasi kesehatan yang dapat digunakan melalui perangkat Android maupun Desktop.

---

## 🚀 Fitur Utama

### 1. GPS Activity Tracking
- Perekaman lokasi pengguna secara real-time.
- Marker lokasi dengan animasi pergerakan yang halus (*smooth glide*).
- Visualisasi perjalanan menggunakan polyline.
- Penghitungan jarak dan durasi aktivitas.
- Deteksi waktu berhenti otomatis (*auto-pause*).
- Pemisahan segmen perjalanan berdasarkan kondisi pergerakan.

### 2. Interactive Map
- Menampilkan peta interaktif.
- Menampilkan riwayat perjalanan pengguna.
- Visualisasi jalur perjalanan berdasarkan koordinat GPS.
- Kompas dan indikator arah pergerakan.
- Mode tampilan North-up dan Heading-up.

### 3. Weather Information
- Informasi kondisi cuaca melalui Open-Meteo.

| Open-Meteo API | Pengambilan data cuaca berdasarkan latitude dan longitude |

- Menampilkan informasi cuaca berdasarkan lokasi pengguna.

### 4. Health Profile
- Pengelolaan nama pengguna.
- Tanggal lahir.
- Berat badan.
- Tinggi badan.
- Perhitungan umur otomatis.
- Perhitungan Indeks Massa Tubuh (IMT).
- Kategori IMT berdasarkan hasil perhitungan.

### 5. Meal Reminder
- Membuat jadwal pengingat makan.
- Mengatur nama jadwal.
- Mengatur waktu pengingat.
- Integrasi dengan layanan notifikasi.

### 6. Crash Log & Bug Monitoring
- Pencatatan error aplikasi.
- Penyimpanan traceback.
- Menampilkan laporan error dalam format log.
- Memeriksa permasalahan aplikasi melalui halaman Profile.
- Menyalin laporan error untuk kebutuhan debugging.

---

## 🛠️ Teknologi yang Digunakan

| Teknologi | Kegunaan |
|---|---|
| Python | Bahasa pemrograman utama |
| Flet 1.1.4 | Framework antarmuka berbasis Flutter |
| flet-map | Rendering peta interaktif |
| flet-geolocator | Pengambilan lokasi GPS |
| BMKG API | Pengambilan informasi cuaca |
| JSON | Penyimpanan data lokal |
| pyproject.toml | Konfigurasi proyek dan dependensi |
| Flet CLI | Proses build aplikasi Android |

Konfigurasi aplikasi, termasuk informasi paket, versi, dependensi, izin perangkat, dan pengaturan build Android, dikelola melalui file `pyproject.toml`.

---

## 📂 Struktur Folder

```text
JAGJAG/
│
├── main.py
├── pyproject.toml
├── requirements.txt
├── README.md
│
├── assets/
│   ├── fonts/
│   ├── icon/
│   │   └── (aset ikon)
│   ├── kamala/
│   │   └── (aset maskot Kamala)
│   ├── icon.png
│   └── splash.png
│
├── data/
│   ├── profiles.json
│   ├── schedules.json
│   ├── history.json
│   └── weather_cache.json
│
└── content/
    │
    ├── _components/
    │   └── (Navbar dan komponen UI bersama)
    │
    ├── config/
    │   └── paths.py
    │
    ├── page/
    │   ├── Home/page.py
    │   ├── Kamala/page.py
    │   ├── Manager/page.py
    │   ├── Map/page.py
    │   ├── Profile/page.py
    │   ├── Record/page.py
    │   └── Time/page.py
    │
    ├── service/
    │   ├── tracker.py
    │   ├── heading.py
    │   ├── history_manager.py
    │   ├── weather_manager.py
    │   ├── profile_manager.py
    │   ├── alarm_manager.py
    │   ├── location_store.py
    │   └── crash_log.py
    │
    └── util/
        ├── math_body_health.py
        └── math_location.py
```

**Keterangan:**

- `main.py`: Titik masuk utama aplikasi.
- `assets/`: Menyimpan aset visual seperti font, ikon, dan gambar.
- `content/_components/`: Menyimpan komponen antarmuka yang digunakan bersama.
- `content/config/`: Mengelola konfigurasi dan lokasi penyimpanan data.
- `content/page/`: Menyimpan seluruh halaman aplikasi.
- `content/service/`: Menyimpan layanan utama untuk pengolahan data dan aktivitas aplikasi.
- `content/util/`: Menyimpan fungsi utilitas pendukung.

Setiap halaman dikelola melalui `Manager` sebagai pusat navigasi dan pengelolaan shared context aplikasi.

---

## 🔄 Alur Kerja Aplikasi

1. `main.py` menginisialisasi aplikasi Flet dan sistem pencatatan error.
2. `Manager` menyiapkan context bersama, termasuk navigasi, platform, dan layanan aplikasi.
3. Halaman Home ditampilkan sebagai halaman awal.
4. Pengguna dapat berpindah ke halaman Map, Record, Time, dan Profile melalui navigasi.
5. Aplikasi meminta izin lokasi dan notifikasi ketika diperlukan pada perangkat Android.
6. Setiap layanan menjalankan tugas sesuai kebutuhan halaman.
7. Apabila terjadi error, sistem mencatat informasi kesalahan ke dalam `crash.log`.

---

## 🛰️ Alur Perekaman GPS

Berikut gambaran proses perekaman aktivitas:

```mermaid
flowchart TD
    A([Buka Record]) --> B[Tampilkan Dialog Start]

    B -->|Back| X[Kembali ke Home]
    B -->|Start| C{Platform Mobile?}

    C -->|Tidak| D[Simulasi simulate_walk]
    C -->|Ya| E{Izin Lokasi dan GPS Aktif?}

    E -->|Tidak| F[Tampilkan Peringatan]
    E -->|Ya| G[Jalankan flet_geolocator]

    G --> H[Terima Data Lokasi GPS]
    D --> I[Pipeline Tracker]
    H --> I

    I --> J[Filter dan Haluskan Koordinat]
    J --> K{Jeda atau Segmen Baru?}

    K -->|Ya| L[Buat Segmen Polyline Baru]
    K -->|Tidak| M[Tambahkan Titik ke Segmen Aktif]

    L --> N[Update Peta dan Marker]
    M --> N

    N --> O{STOP Ditekan 2 Kali?}

    O -->|Belum| G
    O -->|Ya| P[Hentikan GPS dan Flush Pipeline]

    P --> Q{Rute Memenuhi Syarat?}

    Q -->|Tidak| R[Rute Tidak Disimpan]
    Q -->|Ya| S[Hitung Jarak dan Durasi]

    S --> T[Simpan ke history.json]
    T --> U([Kembali ke Home])
```

### Detail Implementasi GPS

**Android**

Pada perangkat Android, `RecordPage` menggunakan `flet-geolocator` untuk mengambil informasi lokasi secara real-time.

Data yang diterima meliputi:

- Latitude dan longitude.
- Akurasi lokasi.
- Kecepatan pergerakan.
- Heading atau arah pergerakan.

Data tersebut diteruskan ke `Pipeline` pada `tracker.py` untuk diproses lebih lanjut, termasuk penyaringan koordinat, deteksi jeda otomatis, dan pemisahan segmen perjalanan.

Marker lokasi menggunakan interpolasi animasi (*glide*) agar perpindahan posisi terlihat lebih halus.

**Desktop**

Pada platform Desktop, aplikasi menggunakan `simulate_walk` untuk menghasilkan koordinat simulasi.

Dengan demikian, alur perekaman, timer, visualisasi polyline, serta penyimpanan riwayat dapat diuji tanpa memerlukan perangkat GPS fisik.

---

## 📱 Penjelasan Halaman Aplikasi

### 1. Home

Lokasi: `content/page/Home/page.py`

Halaman utama yang menampilkan ringkasan informasi pengguna dan kondisi cuaca.

Fungsi utama:

- Menampilkan informasi cuaca BMKG.
- Menampilkan prakiraan cuaca.
- Mengakses informasi profil pengguna.
- Menjadi halaman awal navigasi aplikasi.

Data cuaca diambil secara asynchronous dan memanfaatkan cache lokal ketika koneksi internet tidak tersedia.

### 2. Map

Lokasi: `content/page/Map/page.py`

Halaman untuk melihat riwayat perjalanan yang telah direkam.

Fungsi utama:

- Menampilkan daftar riwayat aktivitas.
- Memvisualisasikan rute perjalanan.
- Menampilkan polyline berdasarkan koordinat.
- Memusatkan peta pada rute yang dipilih.

Pengelolaan data dilakukan melalui `HistoryManager`.

### 3. Record

Lokasi: `content/page/Record/page.py`

Halaman untuk melakukan perekaman aktivitas fisik secara langsung.

Fungsi utama:

- Menampilkan peta real-time.
- Merekam koordinat GPS.
- Menampilkan marker posisi pengguna.
- Menggambar jalur perjalanan berwarna oranye.
- Menampilkan timer aktivitas.
- Menampilkan status sinyal GPS.
- Menampilkan indikator kompas.
- Mendukung mode North-up dan Heading-up.
- Menyediakan tombol STOP dengan konfirmasi tekan dua kali.

### 4. Time

Lokasi: `content/page/Time/page.py`

Halaman pengelolaan jadwal pengingat makan.

Fungsi utama:

- Menambahkan jadwal makan.
- Mengatur nama pengingat.
- Mengatur waktu pengingat.
- Memvalidasi input jadwal.
- Mengintegrasikan jadwal dengan layanan alarm dan notifikasi.

### 5. Profile

Lokasi: `content/page/Profile/page.py`

Halaman pengelolaan informasi kesehatan pengguna.

Fungsi utama:

- Menampilkan informasi biodata.
- Mengatur tanggal lahir.
- Mengatur berat dan tinggi badan.
- Menghitung umur secara otomatis.
- Menghitung Indeks Massa Tubuh (IMT).
- Menampilkan kategori IMT.
- Mengakses pengaturan aplikasi.
- Membuka Crash Log untuk memeriksa error.

---

## 🧩 Service dan Utilitas

| Modul | Fungsi |
|---|---|
| `tracker.py` | Mengelola Pipeline GPS, filter koordinat, deteksi jeda, segmentasi rute, dan simulasi Desktop. |
| `heading.py` | Mengelola HeadingFilter dan pengolahan arah mata angin. |
| `history_manager.py` | Menghitung jarak, durasi aktivitas, membersihkan koordinat, dan menyimpan riwayat. |
| `weather_manager.py` | Mengambil, memproses, menyimpan cache, dan menyediakan fallback offline untuk cuaca Open-Meteo. |
| `profile_manager.py` | Mengelola data profil pengguna. |
| `alarm_manager.py` | Mengelola jadwal pengingat dan integrasi notifikasi. |
| `crash_log.py` | Menangkap dan menyimpan error aplikasi. |
| `content/config/` | Mengelola konfigurasi dan penyimpanan data. |
| `content/util/` | Menyediakan fungsi perhitungan geografis dan kesehatan. |

---

## 💾 Sistem Penyimpanan Data

JAGJAG menggunakan JSON sebagai format penyimpanan data lokal.

Lokasi penyimpanan disesuaikan dengan platform yang digunakan:

- **Desktop:** Data disimpan pada direktori `data/` di root proyek.
- **Android:** Data disimpan pada direktori privat aplikasi.

### Daftar Data

| File | Keterangan |
|---|---|
| `profiles.json` | Menyimpan informasi profil pengguna. |
| `schedules.json` | Menyimpan jadwal pengingat makan. |
| `history.json` | Menyimpan riwayat aktivitas dan koordinat perjalanan. |
| `crash.log` | Menyimpan informasi error dan traceback aplikasi. |

Contoh struktur data profil:

```json
{
    "nama": "Pengguna",
    "tanggal_lahir": "01/01/2005",
    "berat_badan": 60,
    "tinggi_badan": 170
}
```

---

## 💻 Instalasi dan Menjalankan Aplikasi Desktop

Versi Desktop dapat digunakan untuk menguji antarmuka dan sebagian besar alur aplikasi tanpa perangkat Android.

### Prasyarat

- Python 3.11 atau lebih baru.
- Git (opsional).
- Koneksi internet untuk memuat peta dan informasi cuaca Open-Meteo.

Periksa versi Python:

```powershell
python --version
```

### 1. Clone Repository

```powershell
git clone -b flet-version https://github.com/IsekaiRid/tugas-minggu-3.git

cd tugas-minggu-3
```

Jika sudah memiliki folder proyek, langsung buka terminal pada direktori yang berisi `main.py` dan `pyproject.toml`.

### 2. Membuat Virtual Environment

**Windows (PowerShell)**

```powershell
python -m venv .venv

.\.venv\Scripts\Activate.ps1
```

**Linux / macOS**

```bash
python3 -m venv .venv

source .venv/bin/activate
```

### 3. Menginstal Dependensi

```bash
python -m pip install --upgrade pip

python -m pip install -r requirements.txt
```

### 4. Menjalankan Aplikasi

```bash
python main.py
```

Aplikasi akan dijalankan melalui jendela Desktop.

### 5. Pengujian Fitur

Berikut langkah pengujian fitur pada Desktop:

1. **Profile:** Buat profil dengan mengisi nama, tanggal lahir, berat badan, dan tinggi badan.
2. **Home:** Periksa informasi cuaca dan prakiraan berdasarkan lokasi pengguna.
3. **Record:** Tekan Start untuk menjalankan simulasi aktivitas berjalan.
4. **STOP:** Tekan tombol STOP dua kali untuk mengakhiri aktivitas.
5. **Map:** Periksa apakah rute yang telah direkam tersimpan dalam riwayat.
6. **Time:** Tambahkan jadwal pengingat makan.
7. **Profile:** Periksa kembali data pengguna dan menu Crash Log.

### Keterbatasan Desktop

- GPS menggunakan koordinat simulasi melalui `simulate_walk`.
- Tidak menggunakan sensor GPS perangkat keras.
- Sensor kompas perangkat keras tidak aktif.
- Alarm sistem Android tidak tersedia pada mode Desktop.

---

## 📦 Build Aplikasi Android (APK)

Proyek menggunakan Flet CLI untuk membangun aplikasi Android.

### Persyaratan Build

- Python.
- Flutter SDK.
- Android SDK.
- Konfigurasi dependensi pada `pyproject.toml`.

### Perintah Build

Jalankan perintah berikut dari direktori utama proyek:

```bash
flet build apk
```

Proses build akan mengunduh dan menyiapkan komponen yang diperlukan sesuai konfigurasi lingkungan build.

Hasil build APK dapat ditemukan pada direktori:

```text
build/
└── apk/
```

Pastikan konfigurasi package name, permission, versi aplikasi, dan dependensi Android telah disesuaikan sebelum melakukan build.

---

## 🐞 Debugging dan Pemeriksaan Error

JAGJAG menyediakan sistem pencatatan error untuk membantu proses identifikasi masalah aplikasi.

### 1. Melalui Aplikasi

1. Buka halaman Profile.
2. Masuk ke menu pengaturan.
3. Buka Crash Log / Check Bug.
4. Periksa informasi error.
5. Salin laporan untuk kebutuhan debugging.

### 2. Melalui Desktop

File log tersedia pada direktori utama proyek:

```text
JAGJAG/
├── main.py
├── crash.log
└── README.md
```

### 3. Melalui Android ADB

Hubungkan perangkat Android menggunakan USB Debugging.

Bersihkan log sebelumnya:

```bash
adb logcat -c
```

Kemudian tampilkan log yang berkaitan dengan aplikasi:

```bash
adb logcat | grep -iE "python|flutter|flet"
```

Pada Windows PowerShell, alternatifnya:

```powershell
adb logcat | Select-String "python|flutter|flet"
```

---

## 🔒 Privasi dan Penyimpanan

JAGJAG menggunakan penyimpanan lokal berbasis JSON untuk menyimpan informasi profil, jadwal pengingat, dan riwayat aktivitas.

Data lokasi GPS merupakan bagian dari proses perekaman perjalanan dan disimpan sebagai informasi riwayat aktivitas.

Pada Android, penyimpanan menggunakan direktori privat aplikasi.

---

## 📋 Log Pembaruan Versi

### Versi 1.4 RC1
- Memperbaiki bug besar pada proses perekaman GPS.
- Meningkatkan stabilitas pembacaan lokasi, filter koordinat, serta pemisahan segmen perjalanan.
- Memperbaiki alur penekanan STOP dua kali dan penyimpanan rute.
- Menyempurnakan sinkronisasi data pada saat pindah halaman atau aplikasi masuk ke latar belakang.
- Menyediakan mode rilis kandidat untuk pengujian lanjutan sebelum versi stabil.

### Versi 1.3
- Menambahkan **Kamala**, maskot pendamping aplikasi yang menampilkan pesan motivasi sesuai profil dan aktivitas pengguna.
- Menambahkan dukungan untuk catatan kegiatan atau keseharian dari aplikasi Kamala.
- Memperbarui pemuatan data cuaca agar posisi pengguna selalu diperbarui secara tepat.
- Menambahkan pembaruan cuaca berdasarkan perpindahan lokasi lebih dari 3 km dan cache untuk pemakaian offline.
- Melakukan bug fix pada pemrosesan waktu, pemilihan slot cuaca, dan tampilan kartu prakiraan.

### Versi 1.2
- Bug fix pada navigasi halaman dan siklus hidup aplikasi.
- Bug fix pada penyimpanan riwayat serta penghitungan jarak dan durasi.
- Memperbaiki tampilan statistik aktivitas harian dan pengelompokan data 7/30 hari.
- Menambah ketahanan aplikasi terhadap error data profil, jadwal, dan riwayat yang tidak valid.

### Versi 1.1
- Melakukan pemutakhiran penerapan framework Flet ke versi **1.1.4**.
- Menambahkan estimasi kalori dengan memperhitungkan jarak, durasi, dan berat badan pengguna.
- Menambahkan tampilan grafik kalori serta jarak pada riwayat aktivitas.
- Menyempurnakan pengelolaan GPS, kompas, status sinyal, dan indikator pergerakan.
- Memperbaiki bug navigasi, cache cuaca, notifikasi, dan penyimpanan data lokal.

### Versi 1.0
- Rilis awal JAGJAG berbasis Flet untuk Android dan Desktop.
- Melakukan migrasi antarmuka dan alur aplikasi dari Kivy/KivyMD ke **Flet 1.1.4**.
- Menambahkan perekaman GPS, peta interaktif, profil kesehatan, jadwal makan, dan riwayat perjalanan.
- Menambahkan data cuaca berbasis koordinat, penghitungan IMT, dan sistem Crash Log.

---

## 📄 Lisensi

Proyek JAGJAG dikembangkan untuk tujuan pembelajaran, pengembangan perangkat lunak, dan implementasi teknologi pada bidang kesehatan dan kebugaran.

---

**JAGJAG – Track Your Movement, Build a Healthier Life.**