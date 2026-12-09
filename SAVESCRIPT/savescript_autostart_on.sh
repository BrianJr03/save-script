# SAVESCRIPT: start watching at every boot and after the Thor's root service restarts (which can happen when an app using it, like ThorSM, is updated).
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" autostart on > /dev/null 2>&1 &
