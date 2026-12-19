[app]
title = ParcPro Mobile
package.name = parcpromobile
package.domain = org.parcpro
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,ttf
version = 8.1.0
requirements = python3,kivy,kivymd==1.2.0,requests,urllib3,openssl,pillow,arabic-reshaper,python-bidi==0.4.2,six,future,certifi,chardet,idna,pyzbar,libzbar,android,jnius
icon.filename = apk_icon.png
presplash.filename = %(source.dir)s/apk_presplash.png
android.presplash_color = #FFFFFF
orientation = portrait
fullscreen = 0
android.permissions = INTERNET, ACCESS_NETWORK_STATE, CAMERA, WRITE_EXTERNAL_STORAGE, READ_EXTERNAL_STORAGE, READ_MEDIA_IMAGES, WAKE_LOCK
android.api = 34
android.minapi = 21
android.enable_androidx = True
android.gradle_dependencies = androidx.core:core:1.12.0
android.accept_sdk_license = True
android.skip_update = False
android.logcat_filters = *:S python:D
android.archs = arm64-v8a
android.allow_backup = True
android.release_artifact = apk
android.manifest.application_attributes = android:usesCleartextTraffic="true" android:requestLegacyExternalStorage="true"

[buildozer]
log_level = 2
warn_on_root = 1
