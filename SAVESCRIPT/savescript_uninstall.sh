# SAVESCRIPT: stop and remove everything outside this folder. Your backups are kept.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" uninstall > /dev/null 2>&1 &
