
[app]

title = JAGJAG
package.name = jagjag
package.domain = org.isekairid
version = 0.1

source.dir = .
source.include_exts = py,png,jpg,jpeg,kv,atlas,json,otf,ttf,xml
source.exclude_dirs = .venv,.git,.github,bin,.buildozer,__pycache__,tests,platform-tools,p4a-recipes

requirements = hostpython3==3.11.5,python3==3.11.5,kivy==2.3.1,kivymd==2.0.0,materialyoucolor==3.0.4,materialshapes,asynckivy,asyncgui,exceptiongroup,pillow,kivy-garden.mapview,requests,urllib3,idna,charset-normalizer,certifi,pyjnius,android

services = tracker:content/service/tracker.py:foreground:sticky:foregroundServiceType=location

orientation = portrait
fullscreen = 0

icon.filename = %(source.dir)s/assets/icon/icon.png
presplash.filename = %(source.dir)s/assets/img/presplash.jpg
android.presplash_color = #FFFFFF

# (bool) Set to 0 to not automatically hide the splash screen and not override
# the Android activity based on the current active screen of the application.
android.presplash_autoclose = 0

# (bool) Set to 1 to keep the presplash screen on until the app is ready to draw its first frame
android.presplash_keep = 1

# (bool) Enable multidex for older Android versions (>= Android 4.4, API level 19)
android.add_multidex = 1

# (bool) Enable Android App Bundle (AAB) or multiple APKs for different CPU architectures
android.enable_splits = 1

# (bool) Enable jnius for Kivy's interaction with Android APIs
android.jnius = 1

# (bool) Enable wakelock to prevent the device from sleeping for background tasks
android.wakelock = 1

p4a.branch = v2026.05.09
p4a.local_recipes = %(source.dir)s/p4a-recipes

android.gradle_dependencies = com.google.android.gms:play-services-location:21.3.0
android.enable_androidx = True
android.add_compile_options = "sourceCompatibility = 1.8", "targetCompatibility = 1.8"

android.api = 36
android.minapi = 24
android.ndk = 28c
android.archs = arm64-v8a
android.accept_sdk_license = True

android.permissions = INTERNET,ACCESS_FINE_LOCATION,ACCESS_COARSE_LOCATION,FOREGROUND_SERVICE,FOREGROUND_SERVICE_LOCATION,POST_NOTIFICATIONS,WAKE_LOCK,com.android.alarm.permission.SET_ALARM

android.extra_manifest_application_arguments = %(source.dir)s/extra_manifest_application_arguments.xml

android.manifest.launch_mode = singleTask
android.allow_backup = False

android.logcat_filters = *:S python:D

[buildozer]

log_level = 2
warn_on_root = 0
