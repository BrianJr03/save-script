# SAVESCRIPT: start watching: back up each emulator after you close it.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" start > /dev/null 2>&1 &
