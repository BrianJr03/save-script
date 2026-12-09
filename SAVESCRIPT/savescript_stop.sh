# SAVESCRIPT: stop watching.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" stop > /dev/null 2>&1 &
