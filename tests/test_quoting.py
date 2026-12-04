import shlex

from dopa import autostart, hotkey


def test_desktop_exec_quoting():
    assert autostart.exec_line(["/usr/bin/python3", "-m", "dopa", "app"]) == "/usr/bin/python3 -m dopa app"
    assert autostart.exec_line(["/opt/my apps/Dopa.AppImage", "app"]) == '"/opt/my apps/Dopa.AppImage" app'
    assert autostart.exec_line(["/x/100%", "app"]) == "/x/100%% app"
    # inside quotes: ", `, $ and \ get a backslash; the key-file layer then doubles every backslash
    assert autostart.exec_line(['/a "b"/$HOME\\c']) == '"/a \\\\"b\\\\"/\\\\$HOME\\\\\\\\c"'


def test_gnome_command_is_shell_safe():
    cmd = ["/home/o'neil/my apps/Dopa.AppImage", "quick"]
    lit = hotkey.gvariant_str(shlex.join(cmd))
    assert lit.startswith("'") and lit.endswith("'")
    inner = lit[1:-1].replace("\\'", "'").replace("\\\\", "\\")   # GVariant text unescape
    assert shlex.split(inner) == cmd
