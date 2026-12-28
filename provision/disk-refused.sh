#!/bin/sh
# Generic installer: pick-disk.sh refused. Say why in a dialog of the installer (a message to the console stays hidden behind its window),
# then power off. The machine powers off after 60 s also when nobody presses Continue.
# shellcheck source=/dev/null
. /usr/share/debconf/confmodule
why="$(sh /tmp/pick-disk.sh 2>&1 | grep '^generic install:')"	# without the LVM tools' noise
# shellcheck disable=SC2016  # ${why} is filled in by debconf
printf 'Template: efdi/refused\nType: error\nDescription: Nothing was erased. The machine powers off in 60 seconds.\n ${why}\n' > /tmp/refused.templates
debconf-loadtemplate efdi /tmp/refused.templates
db_subst efdi/refused why "$why"
( sleep 60; poweroff -f ) &
db_input critical efdi/refused
db_go
wait
