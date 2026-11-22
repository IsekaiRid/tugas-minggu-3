
[app]

title = JAGJAG
package.name = jagjag
package.domain = org.isekairid
version = 0.1

source.dir = .
source.include_exts = py,png,jpg,jpeg,kv,atlas,json,otf,ttf,xml
source.exclude_dirs = .venv,.git,.github,bin,.buildozer,__pycache__,tests,platform-tools

# Python dan framework
requirements = hostpython3==3.11.5,python3==3.11.5,kivy==2.3.1,kivymd==2.0.0,materialyoucolor,materialshapes,asynckivy,asyncgui,exceptiongroup,pillow,kivy-garden.mapview,requests,urllib3,idna,charset-normalizer,certifi,pyjnius,android

# GPS background service
services = tracker:content/service/tracker.py:foreground:sticky:foregroundServiceType=location

# Tampilan aplikasi
orientation = portrait
fullscreen = 0

icon.filename = %(source.dir)s/assets/icon/icon.png
presplash.filename = %(source.dir)s/assets/img/presplash.jpg
android.presplash_color = #FFFFFF

# Python-for-Android
p4a.branch = v2026.05.09

# Google Play Services Location
android.gradle_dependencies = com.google.android.gms:play-services-location:21.3.0
android.enable_androidx = True

# Java compatibility
android.add_compile_options = "sourceCompatibility = 1.8", "targetCompatibility = 1.8"

# Android SDK / NDK
android.api = 36
android.minapi = 24
android.ndk = 28c
android.archs = arm64-v8a
android.accept_sdk_license = True

# Android permissions
android.permissions = INTERNET,ACCESS_FINE_LOCATION,ACCESS_COARSE_LOCATION,FOREGROUND_SERVICE,FOREGROUND_SERVICE_LOCATION,POST_NOTIFICATIONS,WAKE_LOCK,com.android.alarm.permission.SET_ALARM

# Custom manifest
android.extra_manifest_application_arguments = %(source.dir)s/extra_manifest_application_arguments.xml

# Android application
android.manifest.launch_mode = singleTask
android.allow_backup = False

# Logcat
android.logcat_filters = *:S python:D


[buildozer]

log_level = 2
warn_on_root = 0