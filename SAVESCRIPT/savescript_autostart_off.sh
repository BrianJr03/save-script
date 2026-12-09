# SAVESCRIPT: stop starting at boot.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" autostart off > /dev/null 2>&1 &
