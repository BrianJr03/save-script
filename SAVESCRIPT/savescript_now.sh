# SAVESCRIPT: back up every enabled emulator now.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" now > /dev/null 2>&1 &
