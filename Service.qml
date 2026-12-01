import QtQuick
import Quickshell
import Quickshell.Io

// Background service. The Python daemon watches Apple keyboards' NumLock LEDs
// and fnmode; this QML item only ties its lifetime to the shell plugin.
Item {
  id: root

  readonly property string scriptDir: Qt.resolvedUrl("scripts").toString().replace(/^file:\/\//, "")

  Process {
    id: daemon
    command: ["python3", root.scriptDir + "/fnlock.py"]
    running: true
    stdout: SplitParser {
      onRead: function(line) {
        // JSON status lines; reserved for a future bar widget.
      }
    }
    stderr: SplitParser {
      onRead: function(line) {
        // Diagnostics stay in the shell log.
      }
    }
    onExited: restartTimer.start()
  }

  Timer {
    id: restartTimer
    interval: 2000
    repeat: false
    onTriggered: daemon.running = true
  }
}
