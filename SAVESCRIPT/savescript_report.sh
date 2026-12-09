# SAVESCRIPT: write savescript_report.txt (settings, tools, save folders, log) into this folder.
sh "$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)" report > /dev/null 2>&1 &
