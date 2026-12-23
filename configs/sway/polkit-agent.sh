#!/bin/sh
# Give this session's native PolicyKit dialog the active Dmon palette.
theme="${XDG_CONFIG_HOME:-$HOME/.config}/dmon/theme"
if [ -r "$theme/polkit-kde/kdeglobals" ] &&
   [ -r /usr/lib/qt6/plugins/platformthemes/KDEPlasmaPlatformTheme6.so ] &&
   [ -r /usr/lib/qt6/qml/org/kde/desktop/qmldir ]; then
    export XDG_CONFIG_HOME="$theme/polkit-kde"
    export QT_QPA_PLATFORMTHEME=kde
    export QT_QUICK_CONTROLS_STYLE=org.kde.desktop
elif [ -r "$theme/polkit-quick.conf" ]; then
    export QT_QUICK_CONTROLS_CONF="$theme/polkit-quick.conf"
    export QT_QUICK_CONTROLS_STYLE=Material
    export QT_QPA_PLATFORMTHEME="${QT_QPA_PLATFORMTHEME:-gtk3}"
fi
exec /usr/lib/polkit-kde-authentication-agent-1
